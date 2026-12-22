import java.io.File;
import java.io.IOException;
import java.nio.file.DirectoryStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Random;
import java.util.concurrent.ConcurrentLinkedQueue;
import java.util.concurrent.CyclicBarrier;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.function.DoubleSupplier;
import java.util.function.IntConsumer;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import javax.tools.ToolProvider;

/**
 * Acceptance tests for T-005. Run from the repository root, or pass it as the argument:
 *     javac -d java/out -sourcepath java:tests/java tests/java/RunTests.java
 *     java -cp java/out RunTests
 */
public final class RunTests {
    private static final double[] NOT_FINITE = {
        Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY
    };
    private static final double[] BAD = {
        Double.NaN, Double.POSITIVE_INFINITY, Double.NEGATIVE_INFINITY, 0, -1
    };
    /** Set in the copies of this program that check the case runner itself. */
    private static final String CASES_ONLY = "ratelimiter.casesOnly";

    private static final List<String> failures = new ArrayList<>();
    private static String current = "";
    private static Path root;

    /** A limiter allowing `limit` at once and giving it all back within `window` seconds. */
    private interface Kind {
        Limiter build(double limit, double window, DoubleSupplier clock);
    }

    private static final Kind BUCKET =
        (limit, window, clock) -> new TokenBucket(limit, limit / window, clock);
    private static final Kind WINDOW = SlidingWindow::new;

    private interface Body {
        void run() throws Exception;
    }

    private interface KindBody {
        void run(Kind kind) throws Exception;
    }

    public static void main(String[] args) throws Exception {
        root = Path.of(args.length > 0 ? args[0] : ".");
        test("shared cases", RunTests::sharedCases);
        if (!Boolean.getBoolean(CASES_ONLY)) {
            test("the case runner notices a wrong answer", RunTests::runnerNoticesFailures);
            both("many threads on one client", RunTests::oneKeyManyThreads);
            both("threads while idle clients are removed", RunTests::threadsWithRemoval);
            both("client count", RunTests::clientCount);
            both("memory stays bounded", RunTests::boundedMemory);
            both("retryAfter is enough and not too long", RunTests::retryAfter);
            both("bad settings", RunTests::badSettings);
            both("bad cost, clock and client", RunTests::badCalls);
            both("cost over the limit", RunTests::overTheLimit);
            both("clock going backwards", RunTests::clockBackwards);
            both("huge limit", RunTests::hugeLimit);
            test("window: ten costs of 0.1", RunTests::tenTenths);
            test("window: tiny window at a large clock", RunTests::tinyWindow);
            test("README", RunTests::readme);
        }
        for (String failure : failures) {
            System.out.println("FAIL " + failure);
        }
        System.out.println(failures.size() + " failure(s)");
        System.exit(failures.isEmpty() ? 0 : 1);
    }

    // Checks

    private static void test(String name, Body body) {
        current = name;
        try {
            body.run();
        } catch (Throwable error) {
            fail("threw " + error);
        }
    }

    private static void both(String name, KindBody body) {
        test("TokenBucket: " + name, () -> body.run(BUCKET));
        test("SlidingWindow: " + name, () -> body.run(WINDOW));
    }

    private static void fail(String why) {
        failures.add(current + ": " + why);
    }

    private static void check(boolean ok, String why) {
        if (!ok) {
            fail(why);
        }
    }

    private static void equal(Object expected, Object actual, String what) {
        check(Objects.equals(expected, actual), what + ": expected " + expected + ", got " + actual);
    }

    private static void result(Result r, boolean allowed, long remaining, String what) {
        equal(allowed, r.allowed(), what + " allowed");
        equal(remaining, r.remaining(), what + " remaining");
    }

    private static void throwsA(Class<? extends Throwable> type, Body body, String what) {
        try {
            body.run();
            fail(what + ": nothing was thrown");
        } catch (Throwable error) {
            check(type.isInstance(error), what + ": expected " + type.getSimpleName() + ", got " + error);
        }
    }

    // Shared cases

    private static void sharedCases() throws IOException {
        int files = 0;
        try (DirectoryStream<Path> found =
                Files.newDirectoryStream(root.resolve("shared-cases"), "*.json")) {
            for (Path file : found) {
                if (file.getFileName().toString().startsWith("._")) {
                    continue;
                }
                files++;
                Map<?, ?> top = (Map<?, ?>) Json.parse(Files.readString(file));
                List<?> cases = (List<?>) top.get("cases");
                check(cases != null && !cases.isEmpty(), "no cases in " + file.getFileName());
                if (cases != null) {
                    for (Object one : cases) {
                        runCase((Map<?, ?>) one);
                    }
                }
            }
        }
        check(files > 0, "no case files");
    }

    private static double number(Map<?, ?> map, String key) {
        return (Double) map.get(key);
    }

    private static void runCase(Map<?, ?> one) {
        String name = String.valueOf(one.get("name"));
        double[] now = {0};
        Limiter limiter;
        if (one.containsKey("capacity")) {
            limiter = new TokenBucket(
                number(one, "capacity"), number(one, "refill_per_second"), () -> now[0]);
        } else if (one.containsKey("limit")) {
            limiter = new SlidingWindow(
                number(one, "limit"), number(one, "window_seconds"), () -> now[0]);
        } else {
            fail(name + ": neither capacity nor limit");
            return;
        }
        List<?> steps = (List<?>) one.get("steps");
        check(!steps.isEmpty(), name + ": no steps");
        for (int i = 0; i < steps.size(); i++) {
            Map<?, ?> step = (Map<?, ?>) steps.get(i);
            String where = name + " step " + i;
            now[0] = number(step, "at");
            double cost = step.containsKey("cost") ? number(step, "cost") : 1;
            Result r = limiter.allow(step.get("client"), cost);
            equal(step.get("allowed"), r.allowed(), where + " allowed");
            check(Math.abs(number(step, "remaining") - r.remaining()) < 5e-7,
                where + " remaining: got " + r.remaining());
            Double wanted = (Double) step.get("retry_after");
            Double got = r.retryAfter();
            check(wanted == null ? got == null : got != null && Math.abs(wanted - got) < 5e-7,
                where + " retryAfter: expected " + wanted + ", got " + got);
        }
    }

    private static void runnerNoticesFailures() throws Exception {
        Path copy = scratch();
        Path cases = Files.createDirectory(copy.resolve("shared-cases"));
        equal(1, casesExitCode(copy), "exit code with no case files");
        String good = "{\"cases\": [{\"name\": \"one\", \"capacity\": 2, \"refill_per_second\": 1,"
            + " \"steps\": [{\"at\": 0, \"client\": \"a\", \"allowed\": true,"
            + " \"remaining\": 1, \"retry_after\": 0}]}]}";
        Path file = cases.resolve("case.json");
        Files.writeString(cases.resolve("._case.json"), "not JSON");
        Files.writeString(file, good);
        equal(0, casesExitCode(copy), "exit code with a right answer and a ._ file");
        Files.writeString(file, good.replace("\"remaining\": 1", "\"remaining\": 0"));
        equal(1, casesExitCode(copy), "exit code with a wrong expected value");
        Files.writeString(file, "{\"cases\": []}");
        equal(1, casesExitCode(copy), "exit code with zero cases");
        Files.writeString(file, good.replace("\"capacity\"", "\"size\""));
        equal(1, casesExitCode(copy), "exit code with an unknown kind of case");
    }

    /** A new folder under java/out, which is to be ignored by git. */
    private static Path scratch() throws IOException {
        Path out = Files.createDirectories(root.resolve("java/out"));
        return Files.createTempDirectory(out, "test-");
    }

    private static String javaCommand() {
        return Path.of(System.getProperty("java.home"), "bin", "java").toString();
    }

    private static int casesExitCode(Path repository) throws Exception {
        return exitCode(javaCommand(), "-D" + CASES_ONLY + "=true",
            "-cp", System.getProperty("java.class.path"), "RunTests", repository.toString());
    }

    private static int exitCode(String... command) throws Exception {
        Process process = new ProcessBuilder(command)
            .redirectOutput(ProcessBuilder.Redirect.DISCARD)
            .redirectError(ProcessBuilder.Redirect.DISCARD)
            .start();
        if (!process.waitFor(60, TimeUnit.SECONDS)) {
            process.destroyForcibly();
            throw new IllegalStateException("did not finish: " + String.join(" ", command));
        }
        return process.exitValue();
    }

    // Threads

    /**
     * A client name that makes threads change over while it is being looked up. Each thread's
     * first lookup waits for the others', so unprotected code has them all read the same state.
     * Where a lock stops them arriving together, the wait gives up and they carry on.
     */
    private static final class Key {
        private final CyclicBarrier together;
        private final ThreadLocal<Boolean> waited = ThreadLocal.withInitial(() -> false);

        Key(int threads) {
            together = new CyclicBarrier(threads);
        }

        @Override
        public int hashCode() {
            try {
                if (!waited.get()) {
                    waited.set(true);
                    try {
                        together.await(200, TimeUnit.MILLISECONDS);
                    } catch (java.util.concurrent.TimeoutException
                            | java.util.concurrent.BrokenBarrierException gaveUp) {
                        // carry on
                    }
                }
                Thread.sleep(1);
            } catch (InterruptedException e) {
                throw new IllegalStateException(e);
            }
            return 1;
        }
    }

    private static void runThreads(int count, IntConsumer work) throws InterruptedException {
        ConcurrentLinkedQueue<Throwable> errors = new ConcurrentLinkedQueue<>();
        List<Thread> threads = new ArrayList<>();
        for (int i = 0; i < count; i++) {
            int index = i;
            Thread thread = new Thread(() -> {
                try {
                    work.accept(index);
                } catch (Throwable error) {
                    errors.add(error);
                }
            });
            thread.setDaemon(true);
            threads.add(thread);
            thread.start();
        }
        for (Thread thread : threads) {
            thread.join(60_000);
            check(!thread.isAlive(), "a thread did not finish");
        }
        check(errors.isEmpty(), "errors in threads: " + errors.peek());
    }

    private static void oneKeyManyThreads(Kind kind) throws InterruptedException {
        Limiter limiter = kind.build(5, 10, () -> 0);
        Key key = new Key(16);
        AtomicInteger allowed = new AtomicInteger();
        runThreads(16, index -> {
            for (int i = 0; i < 20; i++) {
                if (limiter.allow(key).allowed()) {
                    allowed.incrementAndGet();
                }
            }
        });
        equal(5, allowed.get(), "calls allowed");
    }

    private static void threadsWithRemoval(Kind kind) throws InterruptedException {
        double[] now = {0};
        Limiter limiter = kind.build(5, 10, () -> now[0]);
        Key[] shared = {new Key(8), new Key(8)};
        for (int turn = 0; turn < 10; turn++) {
            now[0] = turn * 10.0;  // everyone from the turn before is now idle
            AtomicInteger[] allowed = {new AtomicInteger(), new AtomicInteger()};
            int number = turn;
            runThreads(8, index -> {
                for (int i = 0; i < 10; i++) {
                    limiter.allow(List.of(number, index, i));  // a new client every time
                    for (int k = 0; k < shared.length; k++) {
                        if (limiter.allow(shared[k]).allowed()) {
                            allowed[k].incrementAndGet();
                        }
                    }
                }
            });
            equal(5, allowed[0].get(), "turn " + turn + " first key allowed");
            equal(5, allowed[1].get(), "turn " + turn + " second key allowed");
        }
    }

    // Idle clients

    private static void clientCount(Kind kind) {
        Limiter limiter = kind.build(5, 10, () -> 0);
        equal(0, limiter.clientCount(), "at first");
        for (String name : new String[] {"a", "b", "a", "c", "a"}) {
            limiter.allow(name);
        }
        equal(3, limiter.clientCount(), "after three clients");
    }

    private static void boundedMemory(Kind kind) {
        double[] now = {0};
        Limiter limiter = kind.build(5, 10, () -> now[0]);
        for (int turn = 0; turn < 200; turn++) {
            now[0] = turn * 10.0;
            for (int i = 0; i < 100; i++) {
                limiter.allow(turn * 100 + i);
            }
            int count = limiter.clientCount();
            if (count < 100 || count > 300) {
                fail("turn " + turn + ": " + count + " clients kept");
                return;
            }
        }
        Limiter idle = kind.build(5, 10, () -> now[0]);
        now[0] = 0;
        for (int i = 0; i < 500; i++) {
            idle.allow(i, 5);
        }
        equal(500, idle.clientCount(), "all in use");
        now[0] = 8;
        for (int i = 0; i < 2000; i++) {
            idle.allow("still here");
        }
        check(!idle.allow(0, 5).allowed(), "a client that is not yet idle was forgotten");
        now[0] = 1000;
        for (int i = 0; i < 2000; i++) {
            idle.allow("still here");
        }
        check(idle.clientCount() <= 10, idle.clientCount() + " clients left after going idle");
        check(idle.allow(0, 5).allowed(), "a returning client starts afresh");
    }

    // Behaviour

    private static void retryAfter(Kind kind) {
        for (double base : new double[] {0, 1e6, 1.8e9}) {
            for (double window : new double[] {0.01, 1, 60}) {
                String what = "clock " + base + " window " + window;
                Random random = new Random(1);
                int refusals = 0;
                for (int trial = 0; trial < 200; trial++) {
                    double[] now = {base + random.nextDouble() * 100};
                    Limiter limiter = kind.build(5, window, () -> now[0]);
                    for (int i = 0; i < 8; i++) {
                        now[0] += random.nextDouble() * window / 4;
                        limiter.allow("a", 1 + random.nextInt(3));
                    }
                    int cost = 1 + random.nextInt(5);
                    Result refused = limiter.allow("a", cost);
                    if (refused.allowed()) {
                        continue;
                    }
                    refusals++;
                    double at = now[0];
                    double early = refused.retryAfter() - 1e-5;
                    if (early > 0) {
                        now[0] = at + early;
                        if (limiter.allow("a", cost).allowed()) {
                            fail(what + " trial " + trial + ": allowed too early");
                            return;
                        }
                    }
                    now[0] = at + refused.retryAfter();
                    if (!limiter.allow("a", cost).allowed()) {
                        fail(what + " trial " + trial + ": refused after retryAfter");
                        return;
                    }
                }
                check(refusals > 0, what + ": nothing was refused");
            }
        }
    }

    private static void badSettings(Kind kind) {
        for (double bad : BAD) {
            // Straight to the constructors, so both settings get the bad value itself.
            throwsA(IllegalArgumentException.class, () -> {
                if (kind == BUCKET) {
                    new TokenBucket(bad, 1, () -> 0);
                } else {
                    new SlidingWindow(bad, 10, () -> 0);
                }
            }, "first setting " + bad);
            throwsA(IllegalArgumentException.class, () -> {
                if (kind == BUCKET) {
                    new TokenBucket(5, bad, () -> 0);
                } else {
                    new SlidingWindow(5, bad, () -> 0);
                }
            }, "second setting " + bad);
        }
    }

    private static void badCalls(Kind kind) {
        double[] now = {0};
        Limiter limiter = kind.build(5, 10, () -> now[0]);
        for (double cost : BAD) {
            throwsA(IllegalArgumentException.class, () -> limiter.allow("a", cost), "cost " + cost);
        }
        throwsA(NullPointerException.class, () -> limiter.allow(null), "null client");
        throwsA(NullPointerException.class, () -> limiter.allow(null, 2), "null client with a cost");
        equal(0, limiter.clientCount(), "clients after refused arguments");
        result(limiter.allow("a"), true, 4, "after refused arguments");
        limiter.allow("b");
        for (double bad : NOT_FINITE) {
            now[0] = bad;
            throwsA(IllegalArgumentException.class, () -> limiter.allow("c"), "clock " + bad);
        }
        equal(2, limiter.clientCount(), "clients after a bad clock");
        now[0] = 0;
        result(limiter.allow("a", 4), true, 0, "after a bad clock");

        // With both clients idle, a refused argument must not have removed them.
        now[0] = 1000;
        throwsA(NullPointerException.class, () -> limiter.allow(null), "null client, others idle");
        equal(2, limiter.clientCount(), "clients after a null client");
        now[0] = Double.POSITIVE_INFINITY;
        throwsA(IllegalArgumentException.class, () -> limiter.allow("c"), "clock, others idle");
        equal(2, limiter.clientCount(), "clients after a bad clock, others idle");
    }

    private static void overTheLimit(Kind kind) {
        double[] now = {0};
        Limiter limiter = kind.build(5, 10, () -> now[0]);
        Result first = limiter.allow("a", 6);
        result(first, false, 5, "cost 6");
        equal(null, first.retryAfter(), "cost 6 retryAfter");
        Result all = limiter.allow("a", 5);
        result(all, true, 0, "cost 5");
        equal(0.0, all.retryAfter(), "allowed retryAfter");
        now[0] = 1000;
        Result later = limiter.allow("a", 6);
        result(later, false, 5, "cost 6 later");
        equal(null, later.retryAfter(), "cost 6 later retryAfter");
    }

    private static void clockBackwards(Kind kind) {
        double[] now = {100};
        Limiter limiter = kind.build(5, 10, () -> now[0]);
        limiter.allow("a", 5);
        double wait = limiter.allow("a").retryAfter();
        for (double earlier : new double[] {50, 0, -5, 100}) {
            now[0] = earlier;
            Result again = limiter.allow("a");
            result(again, false, 0, "clock " + earlier);
            check(Math.abs(again.retryAfter() - wait) < 5e-7, "clock " + earlier + " retryAfter");
        }
        now[0] = 100 + wait;
        check(limiter.allow("a").allowed(), "allowed once the clock catches up");
    }

    private static void hugeLimit(Kind kind) {
        Limiter limiter = kind.build(1e30, 10, () -> 0);
        result(limiter.allow("a"), true, Long.MAX_VALUE, "limit 1e30");
    }

    private static void tenTenths() {
        Limiter limiter = new SlidingWindow(1, 10, () -> 0);
        for (int i = 0; i < 10; i++) {
            check(limiter.allow("a", 0.1).allowed(), "cost number " + (i + 1) + " was refused");
        }
        result(limiter.allow("a", 0.1), false, 0, "eleventh");
    }

    private static void tinyWindow() {
        double[] now = {1.8e9};
        Limiter limiter = new SlidingWindow(1, 1e-9, () -> now[0]);
        check(limiter.allow("a").allowed(), "first call");
        Result refused = limiter.allow("a");
        check(!refused.allowed(), "second call at the same time");
        now[0] += refused.retryAfter();
        check(limiter.allow("a").allowed(), "refused after waiting " + refused.retryAfter());
    }

    // README

    private static void readme() throws Exception {
        String text = Files.readString(root.resolve("README.md"));
        // The last two are for the example; the first two run the tests.
        for (String command : new String[] {
                "javac -d java/out -sourcepath java",
                "RunTests.java",
                "java -cp java/out RunTests",
                "javac -d java/out -sourcepath java Example.java",
                "java -cp java/out Example"}) {
            check(text.contains(command), "does not give the command: " + command);
        }
        check(text.contains("JDK 21"), "does not say JDK 21");
        Matcher block = Pattern.compile("(?ms)^```java\\s*$(.*?)^```").matcher(text);
        String example = null;
        while (example == null && block.find()) {
            if (block.group(1).contains("class Example")) {
                example = block.group(1);
            }
        }
        if (example == null) {
            fail("no java block with class Example");
            return;
        }
        Path folder = scratch();
        Path source = Files.writeString(folder.resolve("Example.java"), example);
        String out = folder.resolve("out").toString();
        int compiled = ToolProvider.getSystemJavaCompiler().run(null, null, null,
            // An empty classpath: otherwise javac finds the library in java/out and leaves it out of this folder.
            "-classpath", folder.toString(),
            "-d", out, "-sourcepath", root.resolve("java").toString(), source.toString());
        equal(0, compiled, "javac exit code for the example");
        if (compiled == 0) {
            equal(0, exitCode(javaCommand(), "-cp", out + File.pathSeparator, "Example"),
                "exit code of the example");
        }
    }
}
