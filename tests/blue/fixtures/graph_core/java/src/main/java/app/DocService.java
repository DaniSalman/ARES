package app;

import org.springframework.stereotype.Service;

@Service
public class DocService {

    private final DocRepository docRepository;

    public DocService(DocRepository docRepository) {
        this.docRepository = docRepository;
    }

    public DocDto find(Long id) {
        Doc doc = docRepository.findById(id).orElseThrow();
        return new DocDto(doc.getId(), doc.getBody());
    }

    public void update(Long id, UpdateDocRequest request) {
        Doc doc = docRepository.findById(id).orElseThrow();
        doc.setBody(request.body());
        docRepository.save(doc);
    }

    public void remove(Long id) {
        docRepository.deleteById(id);
    }
}
