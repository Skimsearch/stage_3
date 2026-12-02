package com.skimsearch.crawl;

import org.junit.jupiter.api.Test;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.http.HttpTimeoutException;
import java.nio.charset.StandardCharsets;
import java.time.Duration;

import static org.junit.jupiter.api.Assertions.*;

class GutenbergClientTest {

    @Test
    void splitsHeaderAndBody() {

        String text = """
                Title: Test Book
                Author: Test Author

                *** START OF THE PROJECT GUTENBERG EBOOK TEST ***

                Hello world.
                This is the body.

                *** END OF THE PROJECT GUTENBERG EBOOK TEST ***
                Footer
                """;

        GutenbergClient.BookContent result =
                GutenbergClient.split(text);

        assertTrue(
                result.header().contains("Title: Test Book")
        );

        assertTrue(
                result.header().contains("Author: Test Author")
        );

        assertTrue(
                result.body().contains("Hello world.")
        );

        assertTrue(
                result.body().contains("This is the body.")
        );

        assertFalse(
                result.body().contains("END OF")
        );
    }

    @Test
    void splitsLegacyThisMarkerFormat() {

        String text = """
                Title: Legacy Test Book
                Author: Test Author

                *** START OF THIS PROJECT GUTENBERG EBOOK LEGACY TEST ***

                Legacy body content.

                *** END OF THIS PROJECT GUTENBERG EBOOK LEGACY TEST ***
                Footer
                """;

        GutenbergClient.BookContent result =
                GutenbergClient.split(text);

        assertTrue(
                result.header().contains(
                        "Title: Legacy Test Book"
                )
        );

        assertTrue(
                result.header().contains(
                        "Author: Test Author"
                )
        );

        assertTrue(
                result.body().contains(
                        "Legacy body content."
                )
        );

        assertFalse(
                result.body().contains("END OF")
        );
    }

    @Test
    void rejectsBodyLargerThanConfiguredLimit()
            throws Exception {

        byte[] content =
                "12345678901".getBytes(
                        StandardCharsets.UTF_8
                );

        InputStream input =
                new ByteArrayInputStream(content);

        long deadlineNanos =
                System.nanoTime()
                        + Duration.ofSeconds(5).toNanos();

        IOException exception =
                assertThrows(
                        IOException.class,
                        () ->
                                GutenbergClient.readBodyWithLimits(
                                        input,
                                        10,
                                        deadlineNanos
                                )
                );

        assertTrue(
                exception.getMessage().contains(
                        "exceeds maximum size"
                )
        );
    }

    @Test
    void enforcesTotalBodyReadDeadline()
            throws Exception {

        InputStream slowInput =
                new InputStream() {

                    @Override
                    public int read()
                            throws IOException {

                        try {
                            Thread.sleep(5000);

                        } catch (InterruptedException e) {
                            Thread.currentThread().interrupt();
                            throw new IOException(
                                    "Interrupted",
                                    e
                            );
                        }

                        return -1;
                    }
                };

        long deadlineNanos =
                System.nanoTime()
                        + Duration.ofMillis(100).toNanos();

        assertThrows(
                HttpTimeoutException.class,
                () ->
                        GutenbergClient.readBodyWithLimits(
                                slowInput,
                                1024,
                                deadlineNanos
                        )
        );
    }

    @Test
    void rejectsNonPositiveBookId() {

        GutenbergClient client =
                new GutenbergClient();

        assertThrows(
                IllegalArgumentException.class,
                () -> client.download(0)
        );

        assertThrows(
                IllegalArgumentException.class,
                () -> client.download(-1)
        );
    }
}