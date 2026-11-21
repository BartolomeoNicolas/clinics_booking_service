package com.bartolomeo.clinics.booking;

import static org.assertj.core.api.Assertions.assertThat;

import java.nio.file.Files;
import java.nio.file.Path;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.springframework.boot.test.context.ConfigDataApplicationContextInitializer;
import org.springframework.boot.test.context.runner.ApplicationContextRunner;

/**
 * El archivo canonico de secretos vive fuera del repo y entra por
 * {@code spring.config.import}.
 *
 * <p>Si la ubicacion no resuelve a un archivo real, el import se omite en silencio
 * (por eso el import es {@code optional:}): el servicio arranca con los valores por
 * defecto, es decir sin credenciales de la catedra y con la cuenta tecnica sin
 * registrar. El fallo no se ve hasta que se llama a la catedra.
 *
 * <p>Este test levanta el contexto contra un directorio de secretos de mentira y
 * comprueba que lo que hay adentro llega a la configuracion.
 */
@DisplayName("el archivo canonico de secretos")
class CanonicalSecretsImportTest {

    @TempDir
    Path temporal;

    @Test
    @DisplayName("se importa y sus valores llegan a la configuracion")
    void seImportaYSusValoresLlegan() throws Exception {

        Path secretos = temporal.resolve("secrets");
        Files.createDirectories(secretos);
        Files.writeString(secretos.resolve("booking.properties"),
                "CATEDRA_GROUP_ID=grupo-de-prueba\n");

        System.setProperty("CLINICS_SECRETS_DIR", secretos.toString());
        try {
            new ApplicationContextRunner()
                    .withInitializer(new ConfigDataApplicationContextInitializer())
                    // El perfil "test" declara la configuración de la cátedra a mano,
                    // sin placeholder: lo que se quiere comprobar acá es el valor que
                    // llega del archivo.
                    .withPropertyValues("spring.profiles.active=dev")
                    .run(contexto -> assertThat(contexto.getEnvironment()
                            .getProperty("clinics.catedra.kafka.group-id"))
                            .isEqualTo("grupo-de-prueba"));
        } finally {
            System.clearProperty("CLINICS_SECRETS_DIR");
        }
    }
}
