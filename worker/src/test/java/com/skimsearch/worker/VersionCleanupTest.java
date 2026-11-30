package com.skimsearch.worker;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import org.junit.jupiter.api.AfterEach;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

import com.hazelcast.core.HazelcastInstance;
import com.hazelcast.map.IMap;
import com.skimsearch.common.HazelcastNames;

class VersionCleanupTest {

    @TempDir
    Path tmp;

    HazelcastInstance hz;
    TestSupport.TestLogs logs;
    IMap<Long, String> versions;
    IMap<String, Long> meta;

    @BeforeEach
    void setUp() {
        hz = TestSupport.newHazelcast();
        logs = new TestSupport.TestLogs("w-test");
        versions = hz.getMap(HazelcastNames.VERSIONS_MAP);
        meta = hz.getMap(HazelcastNames.META_MAP);
    }

    @AfterEach
    void tearDown() {
        logs.close();
        hz.shutdown();
    }

    private void announceDesignB(long version) {
        hz.<String, int[]>getMap(HazelcastNames.postingsMap(version)).put("love", new int[]{1, 3});
        hz.<Integer, String>getMap(HazelcastNames.booksMap(version)).put(1, "{}");
        versions.put(version, "{}");
    }

    private void announceDesignA(long version) throws IOException {
        Files.writeString(tmp.resolve("index-v" + version + ".db"), "db" + version);
        Files.writeString(tmp.resolve("index-v" + version + ".manifest.json"), "{}");
        versions.put(version, "{}");
    }

    @Test
    void designBDestroysTheMapsOfVersionsOlderThanThePreviousOne() {
        for (long v = 1; v <= 4; v++) {
            announceDesignB(v);
        }
        meta.put(HazelcastNames.PUBLISHED_KEY, 4L);
        VersionCleanup cleanup = new VersionCleanup(hz, "B", tmp, logs.logger());

        assertEquals(List.of(1L, 2L), cleanup.runOnce());

        assertEquals(Set.of(3L, 4L), new TreeSet<>(versions.keySet()));
        // asking for a destroyed map gives back a new, empty one: the data is gone
        assertEquals(0, hz.getMap(HazelcastNames.postingsMap(1)).size());
        assertEquals(0, hz.getMap(HazelcastNames.booksMap(2)).size());
        assertEquals(1, hz.getMap(HazelcastNames.postingsMap(3)).size());
        assertEquals(1, hz.getMap(HazelcastNames.postingsMap(4)).size());
        assertEquals(1, hz.getMap(HazelcastNames.booksMap(4)).size());
    }

    @Test
    void designADeletesTheOldFilesAndKeepsPublishedAndPrevious() throws IOException {
        for (long v = 1; v <= 3; v++) {
            announceDesignA(v);
        }
        meta.put(HazelcastNames.PUBLISHED_KEY, 3L);
        VersionCleanup cleanup = new VersionCleanup(hz, "A", tmp, logs.logger());

        assertEquals(List.of(1L), cleanup.runOnce());

        assertFalse(Files.exists(tmp.resolve("index-v1.db")));
        assertTrue(Files.exists(tmp.resolve("index-v2.db")));
        assertTrue(Files.exists(tmp.resolve("index-v3.db")));
        assertFalse(Files.exists(tmp.resolve("index-v1.manifest.json")));
        assertTrue(Files.exists(tmp.resolve("index-v2.manifest.json")));
        assertTrue(Files.exists(tmp.resolve("index-v3.manifest.json")));
        assertEquals(Set.of(2L, 3L), new TreeSet<>(versions.keySet()));
    }

    @Test
    void nothingIsDeletedUntilSomeVersionIsPublished() {
        announceDesignB(1);
        announceDesignB(2);
        VersionCleanup cleanup = new VersionCleanup(hz, "B", tmp, logs.logger());

        assertEquals(List.of(), cleanup.runOnce());

        assertEquals(1, hz.getMap(HazelcastNames.postingsMap(1)).size());
        assertEquals(Set.of(1L, 2L), new TreeSet<>(versions.keySet()));
    }

    @Test
    void aSecondPassHasNothingLeftToDelete() {
        for (long v = 1; v <= 4; v++) {
            announceDesignB(v);
        }
        meta.put(HazelcastNames.PUBLISHED_KEY, 4L);
        VersionCleanup cleanup = new VersionCleanup(hz, "B", tmp, logs.logger());

        assertEquals(List.of(1L, 2L), cleanup.runOnce());
        assertEquals(List.of(), cleanup.runOnce());
    }

    @Test
    void aMissingFileOfDesignAStillClearsItsManifest() {
        versions.put(1L, "{}");
        versions.put(2L, "{}");
        versions.put(3L, "{}");
        meta.put(HazelcastNames.PUBLISHED_KEY, 3L);
        VersionCleanup cleanup = new VersionCleanup(hz, "A", tmp, logs.logger());

        assertEquals(List.of(1L), cleanup.runOnce());
        assertEquals(Set.of(2L, 3L), new TreeSet<>(versions.keySet()));
    }

    @Test
    void whileAnotherMemberHoldsTheCleanupLockNothingIsDeleted() throws Exception {
        for (long v = 1; v <= 4; v++) {
            announceDesignB(v);
        }
        meta.put(HazelcastNames.PUBLISHED_KEY, 4L);
        VersionCleanup cleanup = new VersionCleanup(hz, "B", tmp, logs.logger());

        IMap<String, String> locks = hz.getMap(VersionCleanup.LOCK_MAP);
        Callable<List<Long>> run = cleanup::runOnce;
        locks.lock(VersionCleanup.LOCK_KEY);                 // held by this thread
        ExecutorService other = Executors.newSingleThreadExecutor();
        try {
            // another thread cannot take it
            assertEquals(List.of(), other.submit(run).get());
            assertEquals(4, versions.size());
        } finally {
            locks.unlock(VersionCleanup.LOCK_KEY);
        }
        try {
            assertEquals(List.of(1L, 2L), other.submit(run).get());
        } finally {
            other.shutdownNow();
        }
    }
}
