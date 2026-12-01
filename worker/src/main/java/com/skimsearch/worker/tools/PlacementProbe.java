package com.skimsearch.worker.tools;

import com.hazelcast.core.DistributedObject;
import com.hazelcast.core.HazelcastInstance;
import com.hazelcast.core.HazelcastInstanceAware;
import com.hazelcast.map.LocalMapStats;

import java.io.Serializable;
import java.util.concurrent.Callable;

/**
 * Runs on every Hazelcast member (through an executor) and reports, for each map that member
 * holds, how many entries it owns as primary and how many it keeps as backup, and how much heap
 * they use. The class must be in the worker jar of every member, so restart the workers with the
 * jar that contains it before using PlacementTool.
 *
 * Result: one line per map, "name|ownedEntries|backupEntries|ownedBytes|backupBytes".
 */
public final class PlacementProbe implements Callable<String>, Serializable, HazelcastInstanceAware {

    private static final long serialVersionUID = 1L;
    private static final String MAP_SERVICE = "hz:impl:mapService";

    private transient HazelcastInstance hz;

    @Override
    public void setHazelcastInstance(HazelcastInstance hazelcastInstance) {
        this.hz = hazelcastInstance;
    }

    @Override
    public String call() {
        StringBuilder out = new StringBuilder();
        for (DistributedObject object : hz.getDistributedObjects()) {
            String name = object.getName();
            if (!MAP_SERVICE.equals(object.getServiceName()) || name.startsWith("__")) {
                continue;
            }
            LocalMapStats stats = hz.getMap(name).getLocalMapStats();
            out.append(name).append('|')
                    .append(stats.getOwnedEntryCount()).append('|')
                    .append(stats.getBackupEntryCount()).append('|')
                    .append(stats.getOwnedEntryMemoryCost()).append('|')
                    .append(stats.getBackupEntryMemoryCost()).append('\n');
        }
        return out.toString();
    }
}
