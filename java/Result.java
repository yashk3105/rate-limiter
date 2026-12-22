/**
 * The answer to one call.
 *
 * @param allowed whether the call was allowed
 * @param remaining whole units left after this call, at most {@code Long.MAX_VALUE}
 * @param retryAfter seconds; 0.0 if allowed, null if it can never be allowed
 */
public record Result(boolean allowed, long remaining, Double retryAfter) {
}
