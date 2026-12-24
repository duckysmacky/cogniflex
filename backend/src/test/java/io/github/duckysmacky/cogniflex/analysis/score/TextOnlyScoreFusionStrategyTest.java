package io.github.duckysmacky.cogniflex.analysis.score;

import io.github.duckysmacky.cogniflex.analysis.AnalysisVerdict;
import io.github.duckysmacky.cogniflex.analysis.ContentType;
import io.github.duckysmacky.cogniflex.analysis.dynamic.DynamicAnalysisResult;
import io.github.duckysmacky.cogniflex.analysis.static_.RuleResult;
import io.github.duckysmacky.cogniflex.analysis.static_.StaticAnalysisResult;
import io.github.duckysmacky.cogniflex.config.TextFusionProperties;
import org.junit.jupiter.api.Test;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

class TextOnlyScoreFusionStrategyTest {
    private final TextOnlyScoreFusionStrategy strategy = new TextOnlyScoreFusionStrategy(
        new TextFusionProperties(-3.2, 0.9, 4.0, Map.of("T8_EM_DASH_DENSITY", 1.0, "T15_SENTENCE_LENGTH_VARIANCE", 2.0))
    );

    @Test
    void textCombinesModelLogitAndStaticScore() {
        StaticAnalysisResult staticResult = new StaticAnalysisResult(ContentType.TEXT, 0.8, null, null);
        DynamicAnalysisResult dynamicResult = new DynamicAnalysisResult(ContentType.TEXT, AnalysisVerdict.AI, 0.6);

        FinalScore score = strategy.combine(staticResult, dynamicResult);

        assertEquals(ContentType.TEXT, score.contentType());
        assertEquals(AnalysisVerdict.AI, score.verdict());
        assertEquals(0.590231, score.aiProbability(), 0.0001);
        assertEquals(0.897636, score.staticWeight(), 0.0001);
        assertEquals(0.102364, score.dynamicWeight(), 0.0001);
    }

    @Test
    void textProbabilityIncreasesWithModelProbabilityAndClampsEndpoints() {
        StaticAnalysisResult text = new StaticAnalysisResult(ContentType.TEXT, 0.0, null, null);

        FinalScore low = strategy.combine(text, new DynamicAnalysisResult(ContentType.TEXT, AnalysisVerdict.HUMAN, 1.0));
        FinalScore mid = strategy.combine(text, new DynamicAnalysisResult(ContentType.TEXT, AnalysisVerdict.AI, 0.5));
        FinalScore high = strategy.combine(text, new DynamicAnalysisResult(ContentType.TEXT, AnalysisVerdict.AI, 1.0));

        assertTrue(low.aiProbability() > 0.0);
        assertTrue(low.aiProbability() < mid.aiProbability());
        assertTrue(mid.aiProbability() < high.aiProbability());
        assertTrue(high.aiProbability() < 1.0);
        assertEquals(0.5, mid.staticWeight());
        assertEquals(0.5, mid.dynamicWeight());
    }

    @Test
    void positiveRuleWeightRaisesProbabilityOncePerMatchedCode() {
        DynamicAnalysisResult model = new DynamicAnalysisResult(ContentType.TEXT, AnalysisVerdict.AI, 0.5);
        RuleResult match = RuleResult.match("T8_EM_DASH_DENSITY", 0.4, List.of());
        StaticAnalysisResult text = new StaticAnalysisResult(ContentType.TEXT, 0.55, List.of(
            match, match,
            RuleResult.noMatch("T15_SENTENCE_LENGTH_VARIANCE", 0.5),
            RuleResult.match("UNKNOWN", 0.5, List.of())
        ), null);

        FinalScore baseline = strategy.combine(new StaticAnalysisResult(ContentType.TEXT, 0.55, null, null), model);
        FinalScore score = strategy.combine(text, model);

        assertTrue(score.aiProbability() > baseline.aiProbability());
        assertEquals(0.5, score.aiProbability(), 0.0001);
    }

    @Test
    void missingStaticResultUsesDynamicOnly() {
        DynamicAnalysisResult dynamicResult = new DynamicAnalysisResult(ContentType.TEXT, AnalysisVerdict.AI, 0.8);

        FinalScore score = strategy.combine(null, dynamicResult);

        assertEquals(0.8, score.aiProbability(), 0.0001);
        assertEquals(AnalysisVerdict.AI, score.verdict());
        assertEquals(0.0, score.staticWeight(), 0.0001);
        assertEquals(1.0, score.dynamicWeight(), 0.0001);
    }

    @Test
    void missingDynamicResultUsesStaticOnly() {
        StaticAnalysisResult staticResult = new StaticAnalysisResult(ContentType.TEXT, 0.8, null, null);

        FinalScore score = strategy.combine(staticResult, null);

        assertEquals(0.8, score.aiProbability(), 0.0001);
        assertEquals(AnalysisVerdict.AI, score.verdict());
        assertEquals(1.0, score.staticWeight(), 0.0001);
        assertEquals(0.0, score.dynamicWeight(), 0.0001);
    }

    @Test
    void imageKeepsDynamicResult() {
        DynamicAnalysisResult dynamicResult = new DynamicAnalysisResult(ContentType.IMAGE, AnalysisVerdict.HUMAN, 0.9);

        FinalScore score = strategy.combine(StaticAnalysisResult.empty(ContentType.IMAGE), dynamicResult);

        assertEquals(ContentType.IMAGE, score.contentType());
        assertEquals(AnalysisVerdict.HUMAN, score.verdict());
        assertEquals(0.1, score.aiProbability(), 0.0001);
        assertEquals(0.0, score.staticWeight(), 0.0001);
        assertEquals(1.0, score.dynamicWeight(), 0.0001);
    }

    @Test
    void videoKeepsDynamicResult() {
        DynamicAnalysisResult dynamicResult = new DynamicAnalysisResult(ContentType.VIDEO, AnalysisVerdict.AI, 0.7);

        FinalScore score = strategy.combine(StaticAnalysisResult.empty(ContentType.VIDEO), dynamicResult);

        assertEquals(ContentType.VIDEO, score.contentType());
        assertEquals(AnalysisVerdict.AI, score.verdict());
        assertEquals(0.7, score.aiProbability(), 0.0001);
    }
}
