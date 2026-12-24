package io.github.duckysmacky.cogniflex.analysis.score;

import io.github.duckysmacky.cogniflex.analysis.ContentType;
import io.github.duckysmacky.cogniflex.analysis.dynamic.DynamicAnalysisResult;
import io.github.duckysmacky.cogniflex.analysis.static_.RuleResult;
import io.github.duckysmacky.cogniflex.analysis.static_.StaticAnalysisResult;
import io.github.duckysmacky.cogniflex.config.TextFusionProperties;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.stereotype.Component;

@Component
@EnableConfigurationProperties(TextFusionProperties.class)
public class TextOnlyScoreFusionStrategy extends ScoreFusionStrategy {
    private static final double EPSILON = 1e-4;
    private static final double DYNAMIC_ONLY_WEIGHT = 1.0;
    private static final double DISABLED_WEIGHT = 0.0;

    private final TextFusionProperties properties;

    public TextOnlyScoreFusionStrategy(TextFusionProperties properties) {
        this.properties = properties;
    }

    @Override
    protected FinalScore combineAvailable(StaticAnalysisResult staticResult, DynamicAnalysisResult dynamicResult) {
        return switch (dynamicResult.contentType()) {
            case TEXT -> combineText(staticResult, dynamicResult);
            case IMAGE, VIDEO -> keepDynamicResult(dynamicResult);
        };
    }

    private FinalScore combineText(StaticAnalysisResult staticResult, DynamicAnalysisResult dynamicResult) {
        double p = Math.clamp(dynamicResult.aiProbability(), EPSILON, 1.0 - EPSILON);
        double modelTerm = properties.modelLogitWeight() * Math.log(p / (1.0 - p));
        double ruleTerm = staticResult.ruleResults().stream()
            .filter(RuleResult::matched)
            .map(RuleResult::ruleCode)
            .distinct()
            .mapToDouble(code -> properties.ruleWeights().getOrDefault(code, 0.0))
            .sum();
        double staticTerm = properties.staticScoreWeight() * staticResult.aiProbability() + ruleTerm;
        double logit = properties.intercept() + modelTerm + staticTerm;
        double aiProbability = 1.0 / (1.0 + Math.exp(-logit));

        // Compare absolute log-odds contributions, splitting evenly when only the intercept remains.
        double total = Math.abs(staticTerm) + Math.abs(modelTerm);
        double staticWeight = total == 0.0 ? 0.5 : Math.abs(staticTerm) / total;

        return FinalScore.fromAiProbability(ContentType.TEXT, aiProbability, staticWeight, 1.0 - staticWeight);
    }

    private FinalScore keepDynamicResult(DynamicAnalysisResult dynamicResult) {
        return FinalScore.fromAiProbability(
            dynamicResult.contentType(),
            dynamicResult.aiProbability(),
            DISABLED_WEIGHT,
            DYNAMIC_ONLY_WEIGHT
        );
    }
}
