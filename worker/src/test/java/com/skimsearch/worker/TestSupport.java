package com.skimsearch.worker;

import com.hazelcast.config.Config;
import com.hazelcast.core.Hazelcast;
import com.hazelcast.core.HazelcastInstance;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.Comparator;
import java.util.UUID;
import java.util.function.BooleanSupplier;
import java.util.stream.Stream;

/** Helpers shared by the worker tests. */
final class TestSupport {

    private TestSupport() {
    }

    /** A single in-process Hazelcast member in a cluster of its own (no multicast, no discovery). */
    static HazelcastInstance newHazelcast() {
        Config config = new Config();
        config.setClusterName("test-" + UUID.randomUUID());
        config.setProperty("hazelcast.logging.type", "none");
        config.getNetworkConfig().getJoin().getMulticastConfig().setEnabled(false);
        config.getNetworkConfig().getJoin().getAutoDetectionConfig().setEnabled(false);
        return Hazelcast.newHazelcastInstance(config);
    }

    /** Polls until the condition holds; fails the test after timeoutMs. */
    static void await(BooleanSupplier condition, long timeoutMs) throws InterruptedException {
        long deadline = System.currentTimeMillis() + timeoutMs;
        while (!condition.getAsBoolean()) {
            if (System.currentTimeMillis() > deadline) {
                throw new AssertionError("condition not met within " + timeoutMs + " ms");
            }
            Thread.sleep(25);
        }
    }

    /** A WorkerLogger that writes to logs/test-... and removes that folder on close. */
    static final class TestLogs implements AutoCloseable {
        private final String runId = "test-" + UUID.randomUUID();
        private final WorkerLogger logger;

        TestLogs(String workerId) {
            this.logger = new WorkerLogger(runId, workerId);
        }

        WorkerLogger logger() {
            return logger;
        }

        @Override
        public void close() {
            logger.close();
            Path dir = Path.of("logs", runId);
            if (Files.exists(dir)) {
                try (Stream<Path> files = Files.walk(dir)) {
                    files.sorted(Comparator.reverseOrder()).forEach(p -> p.toFile().delete());
                } catch (IOException e) {
                    throw new UncheckedIOException(e);
                }
            }
        }
    }
}
