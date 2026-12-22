import java.util.HashMap;
import java.util.Map;
import java.util.Objects;
import java.util.function.DoubleSupplier;

/** Each client has a bucket of {@code capacity} tokens that starts full. */
public final class TokenBucket implements Limiter {
    /**
     * Tokens of slack for rounding in the token arithmetic. Rounding of the clock is handled
     * by rounding retryAfter up instead, so it needs no slack.
     */
    private static final double EPSILON = 1e-9;

    private record Bucket(double tokens, double latest) {
    }

    private final double capacity;
    private final double rate;
    private final DoubleSupplier clock;
    private final double slack;
    private final Map<Object, Bucket> buckets = new HashMap<>();
    private final IdleClients<Bucket> idle = new IdleClients<>(buckets, this::latestIfFull);
    private final Object lock = new Object();

    /** {@code clock} returns the time in seconds. */
    public TokenBucket(double capacity, double refillPerSecond, DoubleSupplier clock) {
        if (!(Double.isFinite(capacity) && capacity > 0
                && Double.isFinite(refillPerSecond) && refillPerSecond > 0)) {
            throw new IllegalArgumentException(
                "capacity and refillPerSecond must be finite and above 0");
        }
        this.capacity = capacity;
        this.rate = refillPerSecond;
        this.clock = clock;
        // A large bucket rounds more coarsely than EPSILON.
        this.slack = Math.max(EPSILON, 4 * Math.ulp(capacity));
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
            return buckets.size();
        }
    }

    private Result allowLocked(Object client, double cost) {
        double now = clock.getAsDouble();
        if (!Double.isFinite(now)) {
            throw new IllegalArgumentException("clock must return a finite time");
        }
        idle.sweep(now);
        Bucket bucket = buckets.get(client);
        if (bucket == null) {
            bucket = new Bucket(capacity, Math.max(now, idle.notBefore()));
            idle.add(client);
        }
        // A clock that goes backwards adds nothing, and `latest` stays where it
        // was so the same time is not refilled twice.
        double tokens = refilled(bucket, now);
        double latest = Math.max(bucket.latest(), now);

        boolean allowed = false;
        Double retryAfter = null;
        if (cost <= capacity) {
            if (tokens + slack >= cost) {
                allowed = true;
                retryAfter = 0.0;
                // May end a hair below 0. Keeping that debt stops slack adding up.
                tokens -= cost;
            } else {
                retryAfter = waitFor(tokens, cost, latest);
            }
        }

        buckets.put(client, new Bucket(tokens, latest));
        // The cast stops at Long.MAX_VALUE.
        long remaining = Math.max(0, (long) Math.floor(tokens + slack));
        return new Result(allowed, remaining, retryAfter);
    }

    private double refilled(Bucket bucket, double now) {
        return Math.min(capacity, bucket.tokens() + Math.max(0, now - bucket.latest()) * rate);
    }

    /** A full bucket answers the same as a new one, so it can be forgotten. */
    private Double latestIfFull(Bucket bucket, double now) {
        return refilled(bucket, now) >= capacity ? bucket.latest() : null;
    }

    /** Seconds after {@code latest} at which the clock will show enough refill. */
    private double waitFor(double tokens, double cost, double latest) {
        double wait = (cost - tokens) / rate;
        double ready = latest + wait;
        if (!Double.isFinite(ready)) {
            return wait;
        }
        // A large clock value can only hold certain times (at Unix time they are
        // about 0.24 microseconds apart), so `ready` may have been rounded to
        // just too early. Move it later until it is enough.
        double step = Math.ulp(ready);
        while (tokens + (ready - latest) * rate + slack < cost) {
            ready += step;
            step *= 2;
        }
        return Math.max(wait, ready - latest);
    }
}
