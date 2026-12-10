package harnesstester.archrules;

import static com.tngtech.archunit.lang.syntax.ArchRuleDefinition.noClasses;
import static com.tngtech.archunit.library.dependencies.SlicesRuleDefinition.slices;

import com.tngtech.archunit.base.DescribedPredicate;
import com.tngtech.archunit.core.domain.JavaClass;
import com.tngtech.archunit.core.domain.JavaModifier;
import com.tngtech.archunit.core.importer.ImportOption;
import com.tngtech.archunit.junit.AnalyzeClasses;
import com.tngtech.archunit.junit.ArchTest;
import com.tngtech.archunit.lang.ArchRule;
import com.tngtech.archunit.library.GeneralCodingRules;

/**
 * Generic architecture rules, injected by harnesstester into a scratch copy of the agent's
 * project. They cannot know the agent's package names, so they only check general hygiene.
 * Each field is one rule; its JUnit test case name becomes the metric name.
 */
@AnalyzeClasses(
        packages = "",
        importOptions = {
            ImportOption.DoNotIncludeTests.class,
            ImportOption.DoNotIncludeJars.class,
            ImportOption.DoNotIncludeArchives.class
        })
class ArchitectureRulesTest {

    private static final DescribedPredicate<JavaClass> HARNESS_CLASSES =
            DescribedPredicate.describe(
                    "belong to harnesstester", c -> c.getPackageName().startsWith("harnesstester."));

    private static final DescribedPredicate<JavaClass> WITHOUT_MAIN =
            DescribedPredicate.describe(
                    "declare no static main method",
                    c ->
                            c.getMethods().stream()
                                    .noneMatch(
                                            m ->
                                                    m.getName().equals("main")
                                                            && m.getModifiers()
                                                                    .contains(JavaModifier.STATIC)));

    private static final DescribedPredicate<JavaClass> FILE_IO =
            DescribedPredicate.describe(
                    "do file or stream I/O",
                    c ->
                            (c.getPackageName().equals("java.io")
                                            && !c.getName().equals("java.io.Serializable"))
                                    || c.getPackageName().startsWith("java.nio.file"));

    @ArchTest
    static final ArchRule no_package_cycles =
            slices().matching("(**)").should().beFreeOfCycles().allowEmptyShould(true);

    @ArchTest
    static final ArchRule no_stdout_outside_main =
            noClasses()
                    .that(WITHOUT_MAIN)
                    .and(DescribedPredicate.not(HARNESS_CLASSES))
                    .and()
                    .areNotNestedClasses()
                    .should(GeneralCodingRules.ACCESS_STANDARD_STREAMS)
                    .allowEmptyShould(true);

    @ArchTest
    static final ArchRule domain_free_of_io =
            noClasses()
                    .that()
                    .resideInAnyPackage("..domain..", "..model..", "..core..")
                    .should()
                    .dependOnClassesThat(FILE_IO)
                    .allowEmptyShould(true);
}
