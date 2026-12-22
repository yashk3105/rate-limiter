import java.util.ArrayDeque;
import java.util.Map;

/**
 * Forgets idle clients a few at a time, so no call has to scan all of them.
 *
 * <p>Not thread safe: call it while holding the limiter's lock.
 */
final class IdleClients<S> {
    /** Clients looked at per call. A call adds at most one, so 2 or more keeps up. */
    private static final int CHECKS = 2;

    interface LatestIfIdle<S> {
        /** Null while the state still matters, otherwise the latest time the client was seen. */
        Double apply(S state, double now);
    }

    private final Map<Object, S> states;
    private final LatestIfIdle<S> latestIfIdle;
    /** Every client in {@code states}, next to check first. */
    private final ArrayDeque<Object> queue = new ArrayDeque<>();
    /**
     * A new client's time starts no earlier than this, so a clock that goes backwards cannot
     * replay time that a forgotten client had already used.
     */
    private double notBefore = Double.NEGATIVE_INFINITY;

    IdleClients(Map<Object, S> states, LatestIfIdle<S> latestIfIdle) {
        this.states = states;
        this.latestIfIdle = latestIfIdle;
    }

    double notBefore() {
        return notBefore;
    }

    /** Call once for each client put into {@code states}. */
    void add(Object client) {
        queue.addLast(client);
    }

    void sweep(double now) {
        for (int i = Math.min(CHECKS, queue.size()); i > 0; i--) {
            Object client = queue.removeFirst();
            Double latest = latestIfIdle.apply(states.get(client), now);
            if (latest == null) {
                queue.addLast(client);
            } else {
                states.remove(client);
                notBefore = Math.max(notBefore, Math.max(now, latest));
            }
        }
    }
}
