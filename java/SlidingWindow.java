import java.math.BigDecimal;
import java.util.ArrayDeque;
import java.util.HashMap;
import java.util.Map;
import java.util.Objects;
import java.util.function.DoubleSupplier;

/**
 * Each client may take up to {@code limit} in any {@code windowSeconds}.
 *
 * <p>It keeps a log of what each client was allowed, so the count is not an estimate.
 */
public final class SlidingWindow implements Limiter {
    /** Slack for costs that have no exact binary value, such as ten costs of 0.1. */
    private static final double EPSILON = 1e-9;

    private static final BigDecimal MOST = BigDecimal.valueOf(Long.MAX_VALUE);

    /** One allowed call, or several made at the same time. */
    private record Entry(double time, BigDecimal cost) {
    }

    private static final class Log {
        final ArrayDeque<Entry> entries = new ArrayDeque<>();  // oldest first
        BigDecimal used = BigDecimal.ZERO;  // exact sum of the costs, so it never drifts
        double latest;  // latest time seen

        Log(double now) {
            latest = now;
        }
    }

    private final double limit;
    private final double window;
    private final DoubleSupplier clock;
    private final BigDecimal ceiling;
    private final Map<Object, Log> logs = new HashMap<>();
    private final IdleClients<Log> idle = new IdleClients<>(logs, this::latestIfExpired);
    private final Object lock = new Object();

    /** {@code clock} returns the time in seconds. */
    public SlidingWindow(double limit, double windowSeconds, DoubleSupplier clock) {
        if (!(Double.isFinite(limit) && limit > 0
                && Double.isFinite(windowSeconds) && windowSeconds > 0)) {
            throw new IllegalArgumentException("limit and windowSeconds must be finite and above 0");
        }
        this.limit = limit;
        this.window = windowSeconds;
        this.clock = clock;
        double slack = Math.max(EPSILON, 4 * Math.ulp(limit));
        // new BigDecimal(double), not valueOf: it is the exact binary value.
        this.ceiling = new BigDecimal(limit).add(new BigDecimal(slack));
    }

    @Override
    public Result allow(Object client, double cost) {
        if (!(Double.isFinite(cost) && cost > 0)) {
            throw new IllegalArgumentException("cost must be finite and above 0");
        }
        Objects.requireNonNull(client, "client");
        synchronized (lock) {
            return allowLocked(client, cost);
        }
    }

    @Override
    public int clientCount() {
        synchronized (lock) {
            return logs.size();
        }
    }

    private Result allowLocked(Object client, double cost) {
        double now = clock.getAsDouble();
        if (!Double.isFinite(now)) {
            throw new IllegalArgumentException("clock must return a finite time");
        }
        idle.sweep(now);
        Log log = logs.get(client);
        if (log == null) {
            log = new Log(Math.max(now, idle.notBefore()));
            logs.put(client, log);
            idle.add(client);
        }
        // A clock that goes backwards frees nothing: `latest` stays where it was.
        log.latest = Math.max(log.latest, now);
        ArrayDeque<Entry> entries = log.entries;
        while (!entries.isEmpty() && log.latest - entries.peekFirst().time() >= window) {
            log.used = log.used.subtract(entries.removeFirst().cost());
        }

        BigDecimal amount = new BigDecimal(cost);
        boolean allowed = false;
        Double retryAfter = null;
        if (cost <= limit) {
            if (log.used.add(amount).compareTo(ceiling) <= 0) {
                allowed = true;
                retryAfter = 0.0;
                log.used = log.used.add(amount);
                // Calls at the same time expire together, so they share an entry.
                if (!entries.isEmpty() && entries.peekLast().time() == log.latest) {
                    amount = entries.removeLast().cost().add(amount);
                }
                entries.addLast(new Entry(log.latest, amount));
            } else {
                retryAfter = waitFor(log, amount);
            }
        }

        // longValue() does not stop at Long.MAX_VALUE, so cap first.
        long remaining = Math.max(0, ceiling.subtract(log.used).min(MOST).longValue());
        return new Result(allowed, remaining, retryAfter);
    }

    /** A log with nothing left to count can be forgotten. */
    private Double latestIfExpired(Log log, double now) {
        if (!log.entries.isEmpty() && now - log.entries.peekLast().time() < window) {
            return null;
        }
        return log.latest;
    }

    /** Seconds after {@code latest} at which enough of the log will have expired. */
    private double waitFor(Log log, BigDecimal amount) {
        BigDecimal excess = log.used.add(amount).subtract(ceiling);
        double time = 0;
        // A refused cost is within the limit, so the log is not empty.
        for (Entry entry : log.entries) {
            time = entry.time();
            excess = excess.subtract(entry.cost());
            if (excess.signum() <= 0) {
                break;
            }
        }
        // Both sums below can round to just too early, so move them later until
        // they pass the same test that expires an entry.
        double ready = time + window;
        double step = Math.ulp(ready);
        while (ready - time < window) {
            ready += step;
            step *= 2;
        }
        double wait = ready - log.latest;
        step = Math.ulp(wait);
        while (log.latest + wait < ready) {
            wait += step;
            step *= 2;
        }
        return wait;
    }
}
