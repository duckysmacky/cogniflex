package io.github.duckysmacky.cogniflex.config;

import org.springframework.boot.context.properties.ConfigurationProperties;

import java.util.Map;

@ConfigurationProperties(prefix = "app.analysis.fusion.text")
public record TextFusionProperties(
    double intercept,
    double modelLogitWeight,
    double staticScoreWeight,
    Map<String, Double> ruleWeights
) {
    public TextFusionProperties {
        ruleWeights = ruleWeights == null ? Map.of() : Map.copyOf(ruleWeights);
    }
}
