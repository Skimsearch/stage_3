package com.skimsearch.worker;

import com.hazelcast.core.HazelcastInstance;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Optional;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class BatchingTaskSinkTest {

    private static final long NEVER_MS = 600_000;     // the timer does not fire during the test
    private static final Set<String> INDEX = Set.of("index");
    private static final Set<String> CRAWL = Set.of("crawl");

    HazelcastInstance hz;
    TestSupport.TestLogs logs;
    DistributedTaskQueue queue;

    @BeforeEach
    void setUp() {
        hz = TestSupport.newHazelcast();
        logs = new TestSupport.TestLogs("w-test");
        queue = new DistributedTaskQueue(hz, 1000, logs.logger());
    }

    @AfterEach
    void tearDown() {
        logs.close();
        hz.shutdown();
    }

    private Optional<Task> claimIndex(long timeoutMs) throws InterruptedException {
        return queue.claimNext("w1", INDEX, timeoutMs);
    }

    @Test
    void aFullBatchBecomesOneIndexTask() throws Exception {
        BatchingTaskSink sink = new BatchingTaskSink(queue, "w1", 3, NEVER_MS, 3);
        try {
            sink.bookReady(1);
            sink.bookReady(2);
            assertTrue(claimIndex(50).isEmpty());          // batch not full yet

            sink.bookReady(3);

            Task task = claimIndex(2000).orElseThrow();
            assertEquals("index", task.getType());
            assertEquals(List.of(1, 2, 3), task.getBookIds());
            assertTrue(claimIndex(50).isEmpty());
        } finally {
            sink.close();
        }
    }

    @Test
    void aPartialBatchIsFlushedByTheTimer() throws Exception {
        BatchingTaskSink sink = new BatchingTaskSink(queue, "w1", 100, 200, 3);
        try {
            sink.bookReady(7);

            Task task = claimIndex(5000).orElseThrow();
            assertEquals(List.of(7), task.getBookIds());
        } finally {
            sink.close();
        }
    }

    @Test
    void closeFlushesTheBooksStillWaiting() throws Exception {
        BatchingTaskSink sink = new BatchingTaskSink(queue, "w1", 100, NEVER_MS, 3);
        sink.bookReady(5);

        sink.close();

        assertEquals(List.of(5), claimIndex(2000).orElseThrow().getBookIds());
    }

    @Test
    void everyBatchGetsItsOwnTaskId() throws Exception {
        BatchingTaskSink sink = new BatchingTaskSink(queue, "w1", 100, NEVER_MS, 3);
        try {
            sink.bookReady(1);
            sink.flush();
            sink.bookReady(2);
            sink.flush();

            Task first = claimIndex(2000).orElseThrow();
            Task second = claimIndex(2000).orElseThrow();
            assertNotEquals(first.getId(), second.getId());
        } finally {
            sink.close();
        }
    }

    @Test
    void emptyOrNullBatchesAreIgnored() throws Exception {
        BatchingTaskSink sink = new BatchingTaskSink(queue, "w1", 3, NEVER_MS, 3);
        try {
            sink.submitIndexBatch(List.of());
            sink.submitIndexBatch(null);

            assertTrue(claimIndex(50).isEmpty());
        } finally {
            sink.close();
        }
    }

    @Test
    void submitIngestCreatesOneTaskPerBookAndNeverTwo() throws Exception {
        BatchingTaskSink sink = new BatchingTaskSink(queue, "w1", 3, NEVER_MS, 3);
        try {
            sink.submitIngest(42);
            sink.submitIngest(42);

            Task task = queue.claimNext("w1", CRAWL, 2000).orElseThrow();
            assertEquals("ingest-42", task.getId());
            assertEquals("ingest", task.getType());
            assertEquals(List.of(42), task.getBookIds());
            assertTrue(queue.claimNext("w1", CRAWL, 50).isEmpty());
        } finally {
            sink.close();
        }
    }
}
