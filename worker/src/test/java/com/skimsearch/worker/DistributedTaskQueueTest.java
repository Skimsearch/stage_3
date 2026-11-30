package com.skimsearch.worker;

import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import org.junit.jupiter.api.AfterEach;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import com.hazelcast.core.HazelcastInstance;
import static com.skimsearch.worker.DistributedTaskQueue.MAP_INFLIGHT;
import static com.skimsearch.worker.DistributedTaskQueue.MAP_LEASES;
import static com.skimsearch.worker.DistributedTaskQueue.QUEUE_INDEX;
import static com.skimsearch.worker.DistributedTaskQueue.QUEUE_INGEST;
import static com.skimsearch.worker.TestSupport.await;

class DistributedTaskQueueTest {

    private static final long LEASE_TTL_MS = 1000;
    private static final Set<String> CRAWL = Set.of("crawl");
    private static final Set<String> INDEX = Set.of("index");

    HazelcastInstance hz;
    TestSupport.TestLogs logs;
    DistributedTaskQueue queue;

    @BeforeEach
    void setUp() {
        hz = TestSupport.newHazelcast();
        logs = new TestSupport.TestLogs("w-test");
        queue = new DistributedTaskQueue(hz, LEASE_TTL_MS, logs.logger());
    }

    @AfterEach
    void tearDown() {
        logs.close();
        hz.shutdown();
    }

    private static Task task(String id, String type, int maxAttempts) {
        return new Task(id, type, List.of(1), 0, maxAttempts);
    }

    private Optional<Task> claim(String worker, Set<String> roles) throws InterruptedException {
        return queue.claimNext(worker, roles, 50);
    }

    @Test
    void submitIsIdempotentByTaskId() {
        assertTrue(queue.submit(task("ingest-1", "ingest", 3)));
        assertFalse(queue.submit(task("ingest-1", "ingest", 3)));

        assertEquals(1, hz.getQueue(QUEUE_INGEST).size());
    }

    @Test
    void aTaskGoesToOnlyOneOfTwoConcurrentWorkers() throws Exception {
        queue.submit(task("ingest-1", "ingest", 3));

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Callable<Optional<Task>> w1 = () -> queue.claimNext("w1", CRAWL, 500);
            Callable<Optional<Task>> w2 = () -> queue.claimNext("w2", CRAWL, 500);
            long claimed = 0;
            for (Future<Optional<Task>> result : pool.invokeAll(List.of(w1, w2))) {
                if (result.get().isPresent()) {
                    claimed++;
                }
            }
            assertEquals(1, claimed);
        } finally {
            pool.shutdownNow();
        }
    }

    @Test
    void eachRoleOnlyClaimsItsOwnKindOfTask() throws Exception {
        queue.submit(task("ingest-1", "ingest", 3));
        queue.submit(task("index-1", "index", 3));

        assertTrue(claim("w", Set.of("search")).isEmpty());
        assertEquals("index-1", claim("w", INDEX).orElseThrow().getId());
        assertEquals("ingest-1", claim("w", CRAWL).orElseThrow().getId());
    }

    @Test
    void aWorkerWithBothRolesTakesIngestBeforeIndex() throws Exception {
        queue.submit(task("index-1", "index", 3));
        queue.submit(task("ingest-1", "ingest", 3));

        Set<String> both = Set.of("crawl", "index");
        assertEquals("ingest-1", claim("w", both).orElseThrow().getId());
        assertEquals("index-1", claim("w", both).orElseThrow().getId());
    }

    @Test
    void completeRecordsTheWorkerAndClearsInflightAndLease() throws Exception {
        queue.submit(task("ingest-1", "ingest", 3));
        Task claimed = claim("w1", CRAWL).orElseThrow();

        queue.complete(claimed, "w1", 42);

        Map<String, String> done = queue.snapshotDone();
        assertTrue(done.containsKey("ingest-1"));
        assertTrue(done.get("ingest-1").contains("\"workerId\":\"w1\""));
        assertTrue(hz.getMap(MAP_INFLIGHT).isEmpty());
        assertTrue(hz.getMap(MAP_LEASES).isEmpty());
    }

    @Test
    void aFailedTaskIsRetriedUntilMaxAttemptsAndThenMovedToFailed() throws Exception {
        queue.submit(task("ingest-1", "ingest", 2));

        Task first = claim("w1", CRAWL).orElseThrow();
        assertEquals(0, first.getAttempts());
        queue.failOrRequeue(first, "w1", "boom");

        Task second = claim("w1", CRAWL).orElseThrow();
        assertEquals(1, second.getAttempts());
        queue.failOrRequeue(second, "w1", "boom");

        assertTrue(claim("w1", CRAWL).isEmpty());
        assertTrue(queue.snapshotFailed().containsKey("ingest-1"));
        assertTrue(hz.getMap(MAP_INFLIGHT).isEmpty());
    }

    @Test
    void renewLeaseOnlyWorksForTheOwner() throws Exception {
        queue.submit(task("ingest-1", "ingest", 3));
        claim("w1", CRAWL).orElseThrow();

        assertTrue(queue.renewLease("ingest-1", "w1"));
        assertFalse(queue.renewLease("ingest-1", "w2"));
        assertFalse(queue.renewLease("does-not-exist", "w1"));
    }

    @Test
    void theReaperRequeuesATaskWhoseLeaseExpired() throws Exception {
        queue.submit(task("ingest-1", "ingest", 3));
        assertTrue(claim("w1", CRAWL).isPresent());
        // w1 never renews, so the lease (1 s) expires and another worker's reaper recovers the task.

        await(() -> {
            queue.reapExpiredLeases("w2");
            return hz.getMap(MAP_INFLIGHT).isEmpty();
        }, 10_000);

        Task retaken = queue.claimNext("w2", CRAWL, 2000).orElseThrow();
        assertEquals("ingest-1", retaken.getId());
        assertEquals(1, retaken.getAttempts());
    }

    @Test
    void aRenewedLeaseKeepsTheTaskWithItsWorker() throws Exception {
        // Hazelcast expires entries with about one second of precision, so a TTL of 1 s can be
        // gone almost at once. Use a longer TTL and renew much more often than that.
        DistributedTaskQueue slow = new DistributedTaskQueue(hz, 3000, logs.logger());
        slow.submit(task("ingest-1", "ingest", 3));
        slow.claimNext("w1", CRAWL, 50).orElseThrow();

        long until = System.currentTimeMillis() + 4500;     // longer than the whole TTL
        while (System.currentTimeMillis() < until) {
            assertTrue(slow.renewLease("ingest-1", "w1"));
            slow.reapExpiredLeases("w2");
            Thread.sleep(100);
        }

        assertTrue(hz.getMap(MAP_INFLIGHT).containsKey("ingest-1"));
        assertTrue(slow.claimNext("w2", CRAWL, 50).isEmpty());
    }

    @Test
    void onlyOneOfTwoReapersRecoversTheTask() throws Exception {
        queue.submit(task("ingest-1", "ingest", 3));
        claim("w1", CRAWL).orElseThrow();
        await(() -> !hz.getMap(MAP_LEASES).containsKey("ingest-1"), 10_000);

        ExecutorService pool = Executors.newFixedThreadPool(2);
        try {
            Callable<Void> reaper2 = () -> {
                queue.reapExpiredLeases("w2");
                return null;
            };
            Callable<Void> reaper3 = () -> {
                queue.reapExpiredLeases("w3");
                return null;
            };
            for (Future<Void> done : pool.invokeAll(List.of(reaper2, reaper3))) {
                done.get();
            }
        } finally {
            pool.shutdownNow();
        }

        assertEquals(1, hz.getQueue(QUEUE_INGEST).size());
        assertEquals(0, hz.getQueue(QUEUE_INDEX).size());
    }
}
