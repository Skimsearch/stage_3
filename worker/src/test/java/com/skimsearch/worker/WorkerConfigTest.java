package com.skimsearch.worker;

import org.junit.jupiter.api.Test;

import java.nio.file.Path;
import java.util.List;
import java.util.Map;
import java.util.Set;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;

class WorkerConfigTest {

    @Test
    void defaultsWhenNothingIsSet() {
        WorkerConfig config = WorkerConfig.fromMap(Map.of());

        assertNotNull(config.workerId());
        assertEquals(Set.of("search"), config.roles());
        assertEquals("local-dev", config.runId());
        assertEquals("skimsearch", config.hzClusterName());
        assertEquals(5701, config.hzPort());
        assertNull(config.hzPublicAddress());
        assertEquals(List.of("127.0.0.1"), config.hzMembers());
        assertEquals(Path.of("data/datalake"), config.datalakeDir());
        assertEquals(Path.of("data/shared-index"), config.sharedIndexDir());
        assertEquals(3, config.maxAttempts());
        assertEquals(5, config.indexBatchSize());
        assertEquals(3000, config.indexBatchFlushMs());
        assertEquals(List.of(), config.seedBooks());
    }

    @Test
    void rolesAreTrimmedLowerCasedAndDeduplicated() {
        WorkerConfig config = WorkerConfig.fromMap(Map.of("WORKER_ROLES", " Crawl , INDEX ,crawl"));

        assertEquals(Set.of("crawl", "index"), config.roles());
    }

    @Test
    void aRoleListWithoutRolesIsRejected() {
        assertThrows(IllegalArgumentException.class,
                () -> WorkerConfig.fromMap(Map.of("WORKER_ROLES", " , ")));
    }

    @Test
    void blankValuesFallBackToTheDefaults() {
        WorkerConfig config = WorkerConfig.fromMap(Map.of("HZ_PORT", "  ", "HZ_CLUSTER_NAME", ""));

        assertEquals(5701, config.hzPort());
        assertEquals("skimsearch", config.hzClusterName());
    }

    @Test
    void hazelcastMembersAndPublicAddressAreParsed() {
        WorkerConfig config = WorkerConfig.fromMap(Map.of(
                "HZ_MEMBERS", "10.0.0.1:5701, 10.0.0.2:5701",
                "HZ_PUBLIC_ADDRESS", " 10.0.0.1:5701 "));

        assertEquals(List.of("10.0.0.1:5701", "10.0.0.2:5701"), config.hzMembers());
        assertEquals("10.0.0.1:5701", config.hzPublicAddress());
    }

    @Test
    void seedBooksAreParsedAndEmptyItemsSkipped() {
        WorkerConfig config = WorkerConfig.fromMap(Map.of("SEED_BOOKS", "1342, 11 ,,84"));

        assertEquals(List.of(1342, 11, 84), config.seedBooks());
    }

    @Test
    void leaseAndReaperSettingsCanBeOverridden() {
        WorkerConfig config = WorkerConfig.fromMap(Map.of(
                "LEASE_TTL_MS", "4000",
                "LEASE_RENEW_MS", "1500",
                "REAPER_INTERVAL_MS", "500",
                "TASK_MAX_ATTEMPTS", "5"));

        assertEquals(4000, config.leaseTtlMs());
        assertEquals(1500, config.leaseRenewMs());
        assertEquals(500, config.reaperIntervalMs());
        assertEquals(5, config.maxAttempts());
    }

    @Test
    void aNonNumericPortIsRejected() {
        assertThrows(NumberFormatException.class,
                () -> WorkerConfig.fromMap(Map.of("HZ_PORT", "abc")));
    }
}
