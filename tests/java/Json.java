import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

/** Just enough JSON for the shared case files: strings have no escapes. */
final class Json {
    private final String text;
    private int at;

    private Json(String text) {
        this.text = text;
    }

    /** Objects become Map, arrays List, numbers Double, plus String, Boolean and null. */
    static Object parse(String text) {
        Json json = new Json(text);
        Object value = json.value();
        json.space();
        if (json.at != text.length()) {
            throw json.bad("text after the value");
        }
        return value;
    }

    private Object value() {
        space();
        if (eat('{')) {
            Map<String, Object> map = new LinkedHashMap<>();
            if (!eat('}')) {
                do {
                    space();
                    String key = string();
                    expect(':');
                    map.put(key, value());
                } while (eat(','));
                expect('}');
            }
            return map;
        }
        if (eat('[')) {
            List<Object> list = new ArrayList<>();
            if (!eat(']')) {
                do {
                    list.add(value());
                } while (eat(','));
                expect(']');
            }
            return list;
        }
        if (at < text.length() && text.charAt(at) == '"') {
            return string();
        }
        if (text.startsWith("true", at)) {
            at += 4;
            return Boolean.TRUE;
        }
        if (text.startsWith("false", at)) {
            at += 5;
            return Boolean.FALSE;
        }
        if (text.startsWith("null", at)) {
            at += 4;
            return null;
        }
        int start = at;
        while (at < text.length() && "+-.eE0123456789".indexOf(text.charAt(at)) >= 0) {
            at++;
        }
        if (start == at) {
            throw bad("expected a value");
        }
        return Double.valueOf(text.substring(start, at));
    }

    private String string() {
        expect('"');
        int end = text.indexOf('"', at);
        if (end < 0 || text.substring(at, end).indexOf('\\') >= 0) {
            throw bad("unterminated or escaped string");
        }
        String found = text.substring(at, end);
        at = end + 1;
        return found;
    }

    private void space() {
        while (at < text.length() && Character.isWhitespace(text.charAt(at))) {
            at++;
        }
    }

    private boolean eat(char wanted) {
        space();
        if (at < text.length() && text.charAt(at) == wanted) {
            at++;
            return true;
        }
        return false;
    }

    private void expect(char wanted) {
        if (!eat(wanted)) {
            throw bad("expected " + wanted);
        }
    }

    private IllegalArgumentException bad(String why) {
        return new IllegalArgumentException("bad JSON at character " + at + ": " + why);
    }
}
