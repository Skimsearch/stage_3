package com.skimsearch.crawl;

import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import java.util.regex.Matcher;
import java.util.regex.Pattern;


public final class GutenbergClient implements BookDownloader {

    private static final Pattern START_MARKER =
            Pattern.compile(
                    "\\*\\*\\* START OF (?:THE|THIS) PROJECT GUTENBERG EBOOK"
            );

    private static final Pattern END_MARKER =
            Pattern.compile(
                    "\\*\\*\\* END OF (?:THE|THIS) PROJECT GUTENBERG EBOOK"
            );

    private static final Duration CONNECT_TIMEOUT =
            Duration.ofSeconds(10);

    private static final Duration REQUEST_TIMEOUT =
            Duration.ofSeconds(30);

    /*
     * Total deadline from the start of the HTTP request until the
     * complete response body has been consumed.
     */
    static final Duration DOWNLOAD_TIMEOUT =
            Duration.ofSeconds(60);

    /*
     * Gutenberg plain-text books should be far below this value.
     * The limit protects the worker from unexpectedly large responses.
     */
    static final long MAX_BODY_BYTES =
            10L * 1024L * 1024L;

    private static final int BUFFER_SIZE =
            8192;

    private final HttpClient client;

    public GutenbergClient() {
        this.client = HttpClient.newBuilder()
                .connectTimeout(CONNECT_TIMEOUT)
                .followRedirects(HttpClient.Redirect.NORMAL)
                .build();
    }

    @Override
    public BookContent download(int bookId)
            throws IOException, InterruptedException {

        if (bookId <= 0) {
            throw new IllegalArgumentException(
                    "bookId must be greater than zero"
            );
        }

        URI uri = URI.create(
                "https://www.gutenberg.org/cache/epub/"
                        + bookId
                        + "/pg"
                        + bookId
                        + ".txt"
        );

        int maxAttempts = 3;

        for (int attempt = 1; attempt <= maxAttempts; attempt++) {

            long deadlineNanos =
                    System.nanoTime()
                            + DOWNLOAD_TIMEOUT.toNanos();

            HttpRequest request = HttpRequest.newBuilder(uri)
                    .timeout(REQUEST_TIMEOUT)
                    .GET()
                    .build();

            HttpResponse<InputStream> response =
                    client.send(
                            request,
                            HttpResponse.BodyHandlers.ofInputStream()
                    );

            int status = response.statusCode();

            try (InputStream body = response.body()) {

                if (status == 200) {

                    rejectOversizedContentLength(
                            response,
                            bookId
                    );

                    String text = readBodyWithLimits(
                            body,
                            MAX_BODY_BYTES,
                            deadlineNanos
                    );

                    return split(text);
                }

                if (status == 429 || status == 503) {

                    if (attempt == maxAttempts) {
                        throw new IOException(
                                "Gutenberg returned HTTP "
                                        + status
                                        + " after "
                                        + maxAttempts
                                        + " attempts for book "
                                        + bookId
                        );
                    }

                    long waitSeconds =
                            retryAfterSeconds(
                                    response,
                                    attempt
                            );

                    Thread.sleep(
                            waitSeconds * 1000L
                    );

                    continue;
                }

                throw new IOException(
                        "Gutenberg returned HTTP "
                                + status
                                + " for book "
                                + bookId
                );
            }
        }

        throw new IOException(
                "Unexpected Gutenberg download failure for book "
                        + bookId
        );
    }

    private static void rejectOversizedContentLength(
            HttpResponse<?> response,
            int bookId
    ) throws IOException {

        String contentLength =
                response.headers()
                        .firstValue("Content-Length")
                        .orElse(null);

        if (contentLength == null) {
            return;
        }

        try {
            long length =
                    Long.parseLong(contentLength);

            if (length > MAX_BODY_BYTES) {
                throw new IOException(
                        "Gutenberg response exceeds maximum size of "
                                + MAX_BODY_BYTES
                                + " bytes for book "
                                + bookId
                );
            }

        } catch (NumberFormatException ignored) {
            /*
             * If Content-Length is malformed, the streaming byte
             * limit below remains authoritative.
             */
        }
    }

    static String readBodyWithLimits(
            InputStream input,
            long maxBytes,
            long deadlineNanos
    ) throws IOException, InterruptedException {

        long remainingNanos =
                deadlineNanos - System.nanoTime();

        if (remainingNanos <= 0) {
            throw new HttpTimeoutException(
                    "Gutenberg total download deadline exceeded"
            );
        }

        ExecutorService executor =
                Executors.newSingleThreadExecutor(
                        runnable -> {
                            Thread thread =
                                    new Thread(
                                            runnable,
                                            "gutenberg-body-reader"
                                    );

                            thread.setDaemon(true);
                            return thread;
                        }
                );

        Future<byte[]> future =
                executor.submit(
                        () -> readLimited(
                                input,
                                maxBytes
                        )
                );

        try {
            byte[] data =
                    future.get(
                            remainingNanos,
                            TimeUnit.NANOSECONDS
                    );

            return new String(
                    data,
                    StandardCharsets.UTF_8
            );

        } catch (TimeoutException e) {

            future.cancel(true);

            try {
                input.close();
            } catch (IOException ignored) {
                // Preserve the timeout as the primary failure.
            }

            throw new HttpTimeoutException(
                    "Gutenberg total download deadline exceeded"
            );

        } catch (ExecutionException e) {

            Throwable cause =
                    e.getCause();

            if (cause instanceof IOException ioException) {
                throw ioException;
            }

            if (cause instanceof RuntimeException runtimeException) {
                throw runtimeException;
            }

            throw new IOException(
                    "Failed while reading Gutenberg response body",
                    cause
            );

        } finally {
            executor.shutdownNow();
        }
    }

    private static byte[] readLimited(
            InputStream input,
            long maxBytes
    ) throws IOException {

        if (maxBytes <= 0) {
            throw new IllegalArgumentException(
                    "maxBytes must be greater than zero"
            );
        }

        ByteArrayOutputStream output =
                new ByteArrayOutputStream();

        byte[] buffer =
                new byte[BUFFER_SIZE];

        long totalBytes = 0;

        int read;

        while (
                (read = input.read(buffer)) != -1
        ) {

            totalBytes += read;

            if (totalBytes > maxBytes) {
                throw new IOException(
                        "Gutenberg response exceeds maximum size of "
                                + maxBytes
                                + " bytes"
                );
            }

            output.write(
                    buffer,
                    0,
                    read
            );
        }

        return output.toByteArray();
    }

    private static long retryAfterSeconds(
            HttpResponse<?> response,
            int attempt
    ) {

        String retryAfter =
                response.headers()
                        .firstValue("Retry-After")
                        .orElse(null);

        if (retryAfter != null) {
            try {
                long seconds =
                        Long.parseLong(retryAfter);

                /*
                 * Avoid sleeping for many hours inside one worker
                 * task. Long server-side Retry-After values are
                 * capped so that the distributed task system can
                 * fail and retry later.
                 */
                return Math.min(
                        seconds,
                        30
                );

            } catch (NumberFormatException ignored) {
                // Fall back to a short incremental delay.
            }
        }

        return Math.min(
                5L * attempt,
                15L
        );
    }

    static BookContent split(String text) {

        Matcher startMatcher =
                START_MARKER.matcher(text);

        Matcher endMatcher =
                END_MARKER.matcher(text);

        if (
                !startMatcher.find()
                        || !endMatcher.find()
        ) {

            throw new IllegalArgumentException(
                    "Project Gutenberg markers not found"
            );
        }

        int start =
                startMatcher.start();

        int end =
                endMatcher.start();

        if (end <= start) {
            throw new IllegalArgumentException(
                    "Invalid Gutenberg marker order"
            );
        }

        int bodyStart =
                text.indexOf(
                        '\n',
                        startMatcher.end()
                );

        if (
                bodyStart < 0
                        || bodyStart >= end
        ) {

            throw new IllegalArgumentException(
                    "Invalid Gutenberg start marker"
            );
        }

        String header =
                text.substring(
                        0,
                        start
                ).trim();

        String body =
                text.substring(
                        bodyStart + 1,
                        end
                ).trim();

        return new BookContent(
                header,
                body
        );
    }

    public record BookContent(
            String header,
            String body
    ) {
    }
}