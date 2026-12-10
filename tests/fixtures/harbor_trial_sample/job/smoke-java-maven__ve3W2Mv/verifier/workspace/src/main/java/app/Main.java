package app;

public final class Main {
    private Main() {}

    static long add(long a, long b) {
        return a + b;
    }

    public static void main(String[] args) {
        if (args.length != 2) {
            System.err.println("usage: java -jar target/app.jar <a> <b>");
            System.exit(2);
        }
        System.out.println(add(Long.parseLong(args[0]), Long.parseLong(args[1])));
    }
}
