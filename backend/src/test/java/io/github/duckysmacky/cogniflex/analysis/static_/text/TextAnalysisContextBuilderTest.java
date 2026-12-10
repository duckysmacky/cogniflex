package io.github.duckysmacky.cogniflex.analysis.static_.text;

import io.github.duckysmacky.cogniflex.analysis.ContentItem;
import io.github.duckysmacky.cogniflex.analysis.ContentItemFactory;
import io.github.duckysmacky.cogniflex.analysis.ContentType;
import io.github.duckysmacky.cogniflex.processing.text.HiddenCharacterScanner;
import io.github.duckysmacky.cogniflex.processing.text.MatchTextNormalizer;
import io.github.duckysmacky.cogniflex.processing.text.ParagraphSplitter;
import io.github.duckysmacky.cogniflex.processing.text.SentenceSegmenter;
import io.github.duckysmacky.cogniflex.processing.text.WordTokenizer;
import org.junit.jupiter.api.Test;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

class TextAnalysisContextBuilderTest {
    private final TextAnalysisContextBuilder builder = new TextAnalysisContextBuilder(
        new HiddenCharacterScanner(),
        new SentenceSegmenter(),
        new WordTokenizer(),
        new ParagraphSplitter(),
        new MatchTextNormalizer()
    );

    @Test
    void buildPopulatesDerivedFieldsFromNormalizedText() {
        ContentItem item = textItem("First sentence here. Second one too!\n\nNew paragraph.");

        TextAnalysisContext context = builder.build(item);

        assertEquals(2, context.paragraphs().size());
        assertEquals(3, context.sentences().size());
        assertTrue(context.wordCount() >= 7);
        assertEquals(context.words().size(), context.wordCount());
        assertEquals(context.sentences().size(), context.sentenceCount());
    }

    @Test
    void buildTokenizesTheTextOnlyOnce() {
        String text = "Dr. Smith paid 3.14 dollars... really?Yes! See e.g. the U.S. site\n\n- a list item\n中文句子。另一个句子。";
        List<String> tokenized = new ArrayList<>();
        WordTokenizer recording = new WordTokenizer() {
            @Override
            public List<String> tokenize(String input, Locale locale) {
                tokenized.add(input);
                return super.tokenize(input, locale);
            }
        };

        TextAnalysisContext context = new TextAnalysisContextBuilder(
            new HiddenCharacterScanner(),
            new SentenceSegmenter(),
            recording,
            new ParagraphSplitter(),
            new MatchTextNormalizer()
        ).build(textItem(text));

        assertEquals(context.sentences(), tokenized);
        assertEquals(new WordTokenizer().tokenize(text, Locale.ROOT), context.words());
        assertEquals(context.wordCount(), context.sentenceWordCounts().stream().mapToInt(Integer::intValue).sum());
    }

    @Test
    void buildComputesNfkcCasefoldedMatchText() {
        // Fullwidth "AI" plus a curly apostrophe should fold to plain lowercase ascii
        ContentItem item = textItem("ＡＩ can’t");

        TextAnalysisContext context = builder.build(item);

        assertTrue(context.matchText().contains("ai can"));
    }

    @Test
    void buildUsesDetectedLocaleFromContentItem() {
        ContentItem item = textItem("Bonjour tout le monde.", Locale.FRENCH);

        TextAnalysisContext context = builder.build(item);

        assertEquals(Locale.FRENCH, context.language());
    }

    @Test
    void buildUsesRootLocaleWhenLocaleIsMissing() {
        ContentItem item = textItem("Text without language metadata.");

        TextAnalysisContext context = builder.build(item);

        assertEquals(Locale.ROOT, context.language());
    }

    @Test
    void buildRejectsNonTextContent() {
        ContentItem item = new ContentItem(ContentType.IMAGE, null, "a.png", new byte[]{1}, Map.of());

        assertThrows(IllegalArgumentException.class, () -> builder.build(item));
    }

    @Test
    void buildRejectsTextItemWithoutAnalyzableText() {
        ContentItem item = new ContentItem(ContentType.TEXT, null, null, null, Map.of());

        assertThrows(IllegalArgumentException.class, () -> builder.build(item));
    }

    private ContentItem textItem(String normalizedText) {
        return textItem(normalizedText, null);
    }

    private ContentItem textItem(String normalizedText, Locale locale) {
        Map<String, String> attributes = locale == null
            ? Map.of(ContentItemFactory.NORMALIZED_TEXT_ATTRIBUTE, normalizedText)
            : Map.of(
                ContentItemFactory.NORMALIZED_TEXT_ATTRIBUTE, normalizedText,
                ContentItemFactory.LOCALE_ATTRIBUTE, locale.toLanguageTag()
            );

        return new ContentItem(
            ContentType.TEXT,
            null,
            null,
            null,
            attributes
        );
    }
}
