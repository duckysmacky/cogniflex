package io.github.duckysmacky.cogniflex.analysis.static_.text.rules;

import io.github.duckysmacky.cogniflex.analysis.ContentItem;
import io.github.duckysmacky.cogniflex.analysis.ContentItemFactory;
import io.github.duckysmacky.cogniflex.analysis.ContentType;
import io.github.duckysmacky.cogniflex.analysis.static_.Evidence;
import io.github.duckysmacky.cogniflex.analysis.static_.config.StaticAnalysisConfig;
import io.github.duckysmacky.cogniflex.analysis.static_.text.TextAnalysisContext;
import io.github.duckysmacky.cogniflex.analysis.static_.text.TextAnalysisContextBuilder;
import io.github.duckysmacky.cogniflex.analysis.static_.text.TextAnalysisRule;
import io.github.duckysmacky.cogniflex.processing.text.HiddenCharacterScanner;
import io.github.duckysmacky.cogniflex.processing.text.MatchTextNormalizer;
import io.github.duckysmacky.cogniflex.processing.text.ParagraphSplitter;
import io.github.duckysmacky.cogniflex.processing.text.SentenceSegmenter;
import io.github.duckysmacky.cogniflex.processing.text.WordTokenizer;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertFalse;

class EvidenceExplanationTest {
    private final TextAnalysisContextBuilder builder = new TextAnalysisContextBuilder(
        new HiddenCharacterScanner(),
        new SentenceSegmenter(),
        new WordTokenizer(),
        new ParagraphSplitter(),
        new MatchTextNormalizer()
    );

    private final StaticAnalysisConfig config = new StaticAnalysisConfig();

    @Test
    void explanationsDoNotRepeatTheMatchedValue() {
        assertNoRepeat(new DirectAiLeakageRule(config), "As an AI language model, I cannot fulfill that request.");
        assertNoRepeat(new KnowledgeCutoffRule(config), "As of my last knowledge update, I don't have access to real-time data.");
        assertNoRepeat(new ConversationalScaffoldRule(config), "Certainly! Here is the summary.\n\nI hope this helps!");
        assertNoRepeat(new PlaceholderLeakageRule(config), "Dear [Your Name], visit example.com to learn more.");
        assertNoRepeat(new FabricatedCitationRule(config), "See (ISBN: 978-3-16-148410-5) and arXiv:2399.12345.");
        assertNoRepeat(new ConfusableScriptRule(config), "The cоmpany is really great today.");
        assertNoRepeat(new RhetoricalTemplateRule(config), "In a world where data is king, we adapt fast.");
        assertNoRepeat(new ZeroWidthCharacterRule(config), "hello" + "​".repeat(5) + "world");
        assertNoRepeat(new EmDashDensityRule(config), "A—b—c. D—e—f.");
        assertNoRepeat(new SmartTypographyConsistencyRule(config), "Well… let us think about it for a while.");
        assertNoRepeat(new MarkdownStructureRule(config), "- **One:** a\n- **Two:** b\n- **Three:** c\n- **Four:** d");
    }

    private void assertNoRepeat(TextAnalysisRule rule, String text) {
        List<Evidence> evidence = rule.evaluate(context(text)).evidence();
        assertFalse(evidence.isEmpty(), rule.code() + " did not match its sample");

        for (Evidence item : evidence) {
            String explanation = item.explanation();
            assertFalse(explanation.contains(item.matchedValue()), explanation);
            // counts and densities belong to matchedValue; U+E0000 names a Unicode block
            assertFalse(explanation.replace("U+E0000", "").matches(".*\\d.*"), explanation);
        }
    }

    private TextAnalysisContext context(String text) {
        return builder.build(new ContentItem(
            ContentType.TEXT,
            null,
            null,
            null,
            Map.of(ContentItemFactory.NORMALIZED_TEXT_ATTRIBUTE, text)
        ));
    }
}
