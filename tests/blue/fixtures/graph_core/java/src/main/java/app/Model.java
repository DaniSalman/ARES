package app;

import jakarta.persistence.Entity;
import jakarta.persistence.Id;
import org.springframework.data.jpa.repository.JpaRepository;

@Entity
public class Doc {
    @Id
    private Long id;
    private Long ownerId;
    private String body;
}

public record DocDto(Long id, String body) {}

public record UpdateDocRequest(String body) {}

public interface DocRepository extends JpaRepository<Doc, Long> {
}
