/**
 * A rate limiter for one process, safe to share between threads.
 *
 * <p>Clients are told apart by {@code equals} and {@code hashCode}, and must not be null.
 */
public interface Limiter {
    /** Takes {@code cost} from the client's allowance if there is room for it. */
    Result allow(Object client, double cost);

    /** The same with a cost of 1. */
    default Result allow(Object client) {
        return allow(client, 1);
    }

    /** Number of clients whose state is being kept. */
    int clientCount();
}
