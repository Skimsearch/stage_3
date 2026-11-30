package com.skimsearch.worker;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.TimeUnit;

import com.hazelcast.core.HazelcastInstance;
import com.hazelcast.map.IMap;
import com.skimsearch.common.HazelcastNames;
import com.skimsearch.indexing.VersionRetention;

/**
 * Deletes the index versions that {@link VersionRetention} says are no longer needed.
 *
 * Design A: removes the files index-v{N}.db and index-v{N}.manifest.json from the shared index folder.
 * Design B: destroys the maps postings-v{N} and books-v{N}, so their RAM is released.
 * In both designs the manifest of the version is removed from "index-versions" last, so a run
 * that fails half way is retried by the next one.
 *
 * Only one member runs the cleanup at a time (an IMap lock taken without waiting). It does not
 * need the build lock: retention never deletes the published version, its predecessor or any
 * newer candidate, and a promotion can only make more versions deletable, never fewer.
 */
public final class VersionCleanup implements AutoCloseable {

    static final String LOCK_MAP = "cleanup-locks";
    static final String LOCK_KEY = "version-cleanup";
    private static final long LOCK_LEASE_SECONDS = 60;

    private final HazelcastInstance hz;
    private final boolean designB;
    private final Path indexDir;
    private final WorkerLogger logger;
    private ScheduledExecutorService scheduler;

    /** design is "A" or "B"; indexDir is the folder where design A keeps its index-v{N}.db files. */
    public VersionCleanup(HazelcastInstance hz, String design, Path indexDir, WorkerLogger logger) {
        this.hz = hz;
        this.designB = "B".equalsIgnoreCase(design == null ? "" : design.trim());
        this.indexDir = indexDir;
        this.logger = logger;
    }

    /** Runs {@link #runOnce()} every intervalMs in a background thread. */
    public synchronized void start(long intervalMs) {
        if (scheduler != null || intervalMs <= 0) {
            return;
        }
        scheduler = Executors.newSingleThreadScheduledExecutor(r -> {
            Thread t = new Thread(r, "version-cleanup");
            t.setDaemon(true);
            return t;
        });
        scheduler.scheduleWithFixedDelay(() -> {
            try {
                runOnce();
            } catch (Exception e) {
                logger.log("version-cleanup-error", "error", e.getMessage());
            }
        }, intervalMs, intervalMs, TimeUnit.MILLISECONDS);
        logger.log("version-cleanup-started", "intervalMs", intervalMs, "design", designB ? "B" : "A");
    }

    /**
     * One cleanup pass. Returns the versions deleted; empty if there was nothing to delete or
     * another member is already running the cleanup.
     */
    public List<Long> runOnce() {
        IMap<String, String> locks = hz.getMap(LOCK_MAP);
        boolean locked;
        try {
            locked = locks.tryLock(LOCK_KEY, 0, TimeUnit.MILLISECONDS, LOCK_LEASE_SECONDS, TimeUnit.SECONDS);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return List.of();
        }
        if (!locked) {
            return List.of();
        }
        try {
            List<Long> deleted = new ArrayList<>();
            for (long version : VersionRetention.deletable(hz)) {
                if (deleteVersion(version)) {
                    deleted.add(version);
                }
            }
            return deleted;
        } finally {
            locks.unlock(LOCK_KEY);
        }
    }

    private boolean deleteVersion(long version) {
        try {
            if (designB) {
                hz.getMap(HazelcastNames.postingsMap(version)).destroy();
                hz.getMap(HazelcastNames.booksMap(version)).destroy();
            } else {
                Files.deleteIfExists(indexDir.resolve("index-v" + version + ".db"));
                // restore() would put the version back into index-versions after a Hazelcast restart
                Files.deleteIfExists(indexDir.resolve("index-v" + version + ".manifest.json"));
            }
            hz.<Long, String>getMap(HazelcastNames.VERSIONS_MAP).remove(version);
            logger.log("version-deleted", "version", version, "design", designB ? "B" : "A");
            return true;
        } catch (IOException | RuntimeException e) {
            // The manifest stays in index-versions, so the next pass tries again.
            logger.log("version-cleanup-error", "version", version, "error", e.getMessage());
            return false;
        }
    }

    @Override
    public synchronized void close() {
        if (scheduler != null) {
            scheduler.shutdownNow();
            scheduler = null;
        }
    }
}
