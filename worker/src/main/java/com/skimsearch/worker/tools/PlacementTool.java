package com.skimsearch.worker.tools;

import com.hazelcast.client.HazelcastClient;
import com.hazelcast.client.config.ClientConfig;
import com.hazelcast.cluster.Member;
import com.hazelcast.core.HazelcastInstance;
import com.hazelcast.partition.Partition;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.time.Duration;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Collections;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.TreeMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/**
 * Shows where the partitions and the entries of the index maps live, and measures how long the
 * cluster takes to rebalance after a member joins or leaves.
 *
 * It connects as a Hazelcast client, so it owns no partitions and does not disturb the cluster.
 * The members answer through PlacementProbe, so they must run the worker jar that contains it.
 *
 * Snapshot:  java -cp worker/target/worker.jar com.skimsearch.worker.tools.PlacementTool --addresses 127.0.0.1:5701
 * Watch:     ... PlacementTool --addresses 127.0.0.1:5701 --watch --csv logs/B-worker-3nodes-run01/placement.csv
 *
 * Options: --addresses host:port,...   --cluster name (default skimsearch)
 *          --maps prefix,prefix|all    (default postings-v,books-v)
 *          --watch  --interval-ms 500  --duration-sec 120  --csv file
 *
 * Rebalance measurement (--watch): the tool samples every interval. When the number of members
 * changes it takes the last sample before the change as the reference and reports
 *   partitionsBalancedMs: until every member owns its share of partitions (max - min <= 1) and the
 *                         entries owned as primary add up to the reference again;
 *   backupsRestoredMs:    until, besides that, the backup entries are at least the reference again
 *                         (two consecutive samples), i.e. the cluster is safe again.
 * Both are counted from the first sample that saw the new member count, so they carry an error of
 * about one interval plus the time of one probe. Use the default maps (the index): the task maps
 * change all the time and would never match the reference.
 */
public final class PlacementTool {

    private static final String DEFAULT_MAPS = "postings-v,books-v";

    record Totals(long owned, long backup, long ownedBytes, long backupBytes) {
        static final Totals ZERO = new Totals(0, 0, 0, 0);

        Totals plus(Totals o) {
            return new Totals(owned + o.owned, backup + o.backup,
                    ownedBytes + o.ownedBytes, backupBytes + o.backupBytes);
        }
    }

    record Sample(Instant ts, int members, Map<String, Integer> partitions,
                  Map<String, Totals> perMember, Map<String, Map<String, Totals>> perMemberMap) {

        long owned() {
            return perMember.values().stream().mapToLong(Totals::owned).sum();
        }

        long backup() {
            return perMember.values().stream().mapToLong(Totals::backup).sum();
        }

        /** Every member owns partitions and the shares differ by at most one. */
        boolean balanced() {
            if (partitions.size() != members) {
                return false;
            }
            int min = Collections.min(partitions.values());
            int max = Collections.max(partitions.values());
            return max - min <= 1;
        }
    }

    private PlacementTool() {
    }

    public static void main(String[] args) throws Exception {
        Map<String, String> opts = parse(args);
        if (opts.containsKey("help")) {
            System.out.println("See the Javadoc of PlacementTool. Options: --addresses --cluster --maps "
                    + "--watch --interval-ms --duration-sec --csv");
            return;
        }
        String cluster = opts.getOrDefault("cluster", System.getenv().getOrDefault("HZ_CLUSTER_NAME", "skimsearch"));
        String addresses = opts.getOrDefault("addresses", "127.0.0.1:5701");
        String maps = opts.getOrDefault("maps", DEFAULT_MAPS);
        List<String> prefixes = "all".equals(maps) ? List.of() : List.of(maps.split(","));
        long intervalMs = Long.parseLong(opts.getOrDefault("interval-ms", "500"));
        long durationMs = Long.parseLong(opts.getOrDefault("duration-sec", "120")) * 1000L;
        Path csv = opts.containsKey("csv") ? Path.of(opts.get("csv")) : null;

        ClientConfig config = new ClientConfig();
        config.setClusterName(cluster);
        for (String address : addresses.split(",")) {
            config.getNetworkConfig().addAddress(address.trim());
        }
        config.getConnectionStrategyConfig().getConnectionRetryConfig().setClusterConnectTimeoutMillis(10_000);

        HazelcastInstance client = HazelcastClient.newHazelcastClient(config);
        try {
            if (opts.containsKey("watch")) {
                watch(client, prefixes, intervalMs, durationMs, csv);
            } else {
                Sample sample = take(client, prefixes);
                printSnapshot(sample);
                writeCsv(csv, sample);
            }
        } finally {
            client.shutdown();
        }
    }

    // ---- sampling ----

    static Sample take(HazelcastInstance client, List<String> prefixes) throws InterruptedException {
        Instant now = Instant.now();
        int members = client.getCluster().getMembers().size();

        Map<String, Integer> partitions = new TreeMap<>();
        for (Partition partition : client.getPartitionService().getPartitions()) {
            Member owner = partition.getOwner();
            if (owner != null) {
                partitions.merge(address(owner), 1, Integer::sum);
            }
        }

        Map<String, Totals> perMember = new TreeMap<>();
        Map<String, Map<String, Totals>> perMemberMap = new TreeMap<>();
        Map<Member, Future<String>> answers = client.getExecutorService("placement")
                .submitToAllMembers(new PlacementProbe());
        for (Map.Entry<Member, Future<String>> answer : answers.entrySet()) {
            String member = address(answer.getKey());
            String report;
            try {
                report = answer.getValue().get(5, TimeUnit.SECONDS);
            } catch (ExecutionException | TimeoutException e) {
                System.err.println("warning: no answer from " + member + ": " + e.getMessage());
                continue;
            }
            Totals total = Totals.ZERO;
            Map<String, Totals> byMap = new TreeMap<>();
            for (String line : report.split("\n")) {
                if (line.isBlank()) {
                    continue;
                }
                String[] f = line.split("\\|");
                if (!matches(f[0], prefixes)) {
                    continue;
                }
                Totals t = new Totals(Long.parseLong(f[1]), Long.parseLong(f[2]),
                        Long.parseLong(f[3]), Long.parseLong(f[4]));
                byMap.put(f[0], t);
                total = total.plus(t);
            }
            perMember.put(member, total);
            perMemberMap.put(member, byMap);
        }
        return new Sample(now, members, partitions, perMember, perMemberMap);
    }

    private static boolean matches(String map, List<String> prefixes) {
        if (prefixes.isEmpty()) {
            return true;
        }
        for (String prefix : prefixes) {
            if (map.startsWith(prefix.trim())) {
                return true;
            }
        }
        return false;
    }

    private static String address(Member member) {
        return member.getAddress().getHost() + ":" + member.getAddress().getPort();
    }

    // ---- watch: rebalance measurement ----

    static void watch(HazelcastInstance client, List<String> prefixes, long intervalMs,
                      long durationMs, Path csv) throws InterruptedException {
        Instant end = Instant.now().plusMillis(durationMs);
        Sample stable = null;          // last sample taken while no membership change was in progress
        int lastMembers = -1;
        int membersBefore = 0;
        Instant changeAt = null;
        Instant balancedAt = null;
        int okStreak = 0;
        long expectedOwned = 0;
        long expectedBackup = 0;

        while (Instant.now().isBefore(end)) {
            Sample s = take(client, prefixes);
            writeCsv(csv, s);
            System.out.printf(Locale.ROOT, "ts=%s event=sample members=%d partitions=%s owned=%d backup=%d%n",
                    s.ts(), s.members(), s.partitions(), s.owned(), s.backup());

            if (lastMembers != -1 && s.members() != lastMembers) {
                if (changeAt == null) {
                    membersBefore = lastMembers;
                }
                changeAt = s.ts();
                balancedAt = null;
                okStreak = 0;
                if (stable != null) {
                    expectedOwned = stable.owned();
                    expectedBackup = stable.backup();
                }
                System.out.printf(Locale.ROOT, "ts=%s event=membership-change before=%d after=%d expectedOwned=%d expectedBackup=%d%n",
                        s.ts(), lastMembers, s.members(), expectedOwned, expectedBackup);
            }
            lastMembers = s.members();

            if (changeAt != null) {
                boolean ownersOk = s.balanced() && s.owned() == expectedOwned;
                boolean backupsOk = ownersOk && s.backup() >= expectedBackup;
                if (ownersOk && balancedAt == null) {
                    balancedAt = s.ts();
                }
                okStreak = backupsOk ? okStreak + 1 : 0;
                if (okStreak >= 2) {
                    System.out.printf(Locale.ROOT,
                            "ts=%s event=rebalance-done membersBefore=%d membersAfter=%d partitionsBalancedMs=%d backupsRestoredMs=%d%n",
                            s.ts(), membersBefore, s.members(),
                            Duration.between(changeAt, balancedAt).toMillis(),
                            Duration.between(changeAt, s.ts()).toMillis());
                    changeAt = null;
                    stable = s;
                    okStreak = 0;
                }
            } else {
                stable = s;
            }
            Thread.sleep(intervalMs);
        }
        if (changeAt != null) {
            System.out.printf(Locale.ROOT, "ts=%s event=rebalance-incomplete membersBefore=%d expectedOwned=%d expectedBackup=%d%n",
                    Instant.now(), membersBefore, expectedOwned, expectedBackup);
        }
    }

    // ---- output ----

    static void printSnapshot(Sample s) {
        System.out.printf(Locale.ROOT, "ts=%s members=%d%n", s.ts(), s.members());
        System.out.printf(Locale.ROOT, "%-22s %10s %12s %12s %10s %10s%n",
                "member", "partitions", "owned", "backup", "ownedMB", "backupMB");
        for (Map.Entry<String, Totals> e : s.perMember().entrySet()) {
            Totals t = e.getValue();
            System.out.printf(Locale.ROOT, "%-22s %10d %12d %12d %10.2f %10.2f%n",
                    e.getKey(), s.partitions().getOrDefault(e.getKey(), 0), t.owned(), t.backup(),
                    t.ownedBytes() / 1_048_576.0, t.backupBytes() / 1_048_576.0);
        }
        System.out.println();
        for (Map.Entry<String, Map<String, Totals>> member : s.perMemberMap().entrySet()) {
            for (Map.Entry<String, Totals> map : member.getValue().entrySet()) {
                Totals t = map.getValue();
                System.out.printf(Locale.ROOT, "  %-22s %-16s owned=%d backup=%d ownedBytes=%d backupBytes=%d%n",
                        member.getKey(), map.getKey(), t.owned(), t.backup(), t.ownedBytes(), t.backupBytes());
            }
        }
    }

    private static void writeCsv(Path csv, Sample s) {
        if (csv == null) {
            return;
        }
        try {
            boolean isNew = !Files.exists(csv);
            if (csv.getParent() != null) {
                Files.createDirectories(csv.getParent());
            }
            List<String> lines = new ArrayList<>();
            if (isNew) {
                lines.add("ts,members,member,partitions,ownedEntries,backupEntries,ownedBytes,backupBytes");
            }
            for (Map.Entry<String, Totals> e : s.perMember().entrySet()) {
                Totals t = e.getValue();
                lines.add(String.join(",", s.ts().toString(), String.valueOf(s.members()), e.getKey(),
                        String.valueOf(s.partitions().getOrDefault(e.getKey(), 0)),
                        String.valueOf(t.owned()), String.valueOf(t.backup()),
                        String.valueOf(t.ownedBytes()), String.valueOf(t.backupBytes())));
            }
            Files.write(csv, lines, StandardCharsets.UTF_8, StandardOpenOption.CREATE, StandardOpenOption.APPEND);
        } catch (IOException e) {
            System.err.println("warning: cannot write " + csv + ": " + e.getMessage());
        }
    }

    private static Map<String, String> parse(String[] args) {
        Map<String, String> options = new LinkedHashMap<>();
        for (int i = 0; i < args.length; i++) {
            String arg = args[i];
            if (!arg.startsWith("--")) {
                throw new IllegalArgumentException("Unexpected argument: " + arg);
            }
            String key = arg.substring(2);
            if (key.equals("watch") || key.equals("help")) {
                options.put(key, "true");
            } else if (i + 1 < args.length) {
                options.put(key, args[++i]);
            } else {
                throw new IllegalArgumentException("Missing value for " + arg);
            }
        }
        return options;
    }
}
