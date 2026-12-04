package app;

import org.springframework.security.access.prepost.PreAuthorize;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/docs")
public class DocController {

    private final DocService docService;

    public DocController(DocService docService) {
        this.docService = docService;
    }

    @GetMapping("/{id}")
    @PreAuthorize("isAuthenticated()")
    public DocDto get(@PathVariable Long id) {
        return docService.find(id);
    }

    @PutMapping("/{id}")
    @PreAuthorize("hasRole('USER')")
    public void update(@PathVariable Long id, @RequestBody UpdateDocRequest request) {
        docService.update(id, request);
    }

    @DeleteMapping("/{id}")
    public void delete(@PathVariable Long id) {
        docService.remove(id);
    }
}
