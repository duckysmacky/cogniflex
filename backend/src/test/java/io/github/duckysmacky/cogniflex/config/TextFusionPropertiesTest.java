package io.github.duckysmacky.cogniflex.config;

import io.github.duckysmacky.cogniflex.analysis.score.TextOnlyScoreFusionStrategy;
import org.junit.jupiter.api.Test;
import org.springframework.boot.test.context.ConfigDataApplicationContextInitializer;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.assertEquals;

class TextFusionPropertiesTest {
    private final ApplicationContextRunner runner = new ApplicationContextRunner()
        .withInitializer(new ConfigDataApplicationContextInitializer())
        .withUserConfiguration(TextOnlyScoreFusionStrategy.class);

    @Test
    void bindsCoefficientsWithEmptyRuleWeights() {
        runner.run(context -> assertEquals(
            new TextFusionProperties(-3.2, 0.9, 4.0, Map.of()),
            context.getBean(TextFusionProperties.class)
        ));
    }

    @Test
    void preservesRuleCodesAndSignedWeights() {
        runner.withPropertyValues("app.analysis.fusion.text.rule-weights[T8_EM_DASH_DENSITY]=-0.3")
            .run(context -> assertEquals(
                Map.of("T8_EM_DASH_DENSITY", -0.3),
                context.getBean(TextFusionProperties.class).ruleWeights()
            ));
    }
}
