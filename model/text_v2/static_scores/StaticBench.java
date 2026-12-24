import io.github.duckysmacky.cogniflex.analysis.ContentItemFactory;
import io.github.duckysmacky.cogniflex.analysis.static_.RuleResult;
import io.github.duckysmacky.cogniflex.analysis.static_.text.TextAnalysisRule;
import io.github.duckysmacky.cogniflex.analysis.static_.text.TextStaticAnalyzer;
import io.github.duckysmacky.cogniflex.processing.text.TextPreprocessingOptions;
import io.github.duckysmacky.cogniflex.processing.text.TextPreprocessor;
import org.springframework.context.annotation.AnnotationConfigApplicationContext;
import java.io.DataInputStream;
import java.nio.charset.StandardCharsets;
import java.util.TreeMap;
import java.util.concurrent.Executor;
import java.util.stream.Collectors;

class StaticBench {
    public static void main(String[] args) throws Exception {
        try (var ctx = new AnnotationConfigApplicationContext()) {
            ctx.registerBean("staticAnalysisExecutor", Executor.class, () -> Runnable::run);
            ctx.scan("io.github.duckysmacky.cogniflex.processing.text",
                     "io.github.duckysmacky.cogniflex.analysis.static_");
            ctx.refresh();
            var prep = ctx.getBean(TextPreprocessor.class);
            var factory = new ContentItemFactory();
            var analyzer = ctx.getBean(TextStaticAnalyzer.class);
            var rules = new TreeMap<String,String>();
            for (var r : ctx.getBeansOfType(TextAnalysisRule.class).values()) {
                if (r.enabled()) rules.put(r.code(), r.category().name());
            }
            System.err.println("Enabled rules: " + rules.size());
            if (rules.isEmpty()) throw new IllegalStateException();
            var in = new DataInputStream(System.in);
            for (int n; (n = in.readInt()) >= 0;) {
                try {
                    var raw = new String(in.readNBytes(n), StandardCharsets.UTF_8);
                    var t = prep.preprocess(raw, TextPreprocessingOptions.forModelInput());
                    var s = analyzer.analyze(factory.fromText(t));
                    var ids = s.ruleResults().stream().filter(RuleResult::matched)
                        .map(RuleResult::ruleCode).sorted().toList();
                    var categories = ids.stream().map(rules::get).collect(Collectors.joining(";"));
                    System.out.println(s.aiProbability()+"\t"+s.evidence().size()+"\t"+
                        String.join(";", ids)+"\t"+categories+"\t"+t.locale().toLanguageTag()+"\t");
                } catch (RuntimeException e) {
                    System.out.println("\t\t\t\t\t"+e.getClass().getSimpleName());
                }
            }
        }
        System.exit(0);
    }
}
