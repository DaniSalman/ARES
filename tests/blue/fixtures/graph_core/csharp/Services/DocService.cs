namespace App.Services;

public class DocService : IDocService
{
    private readonly IDocRepository _repo;
    private readonly IMapper _mapper;

    public DocService(IDocRepository repo, IMapper mapper)
    {
        _repo = repo;
        _mapper = mapper;
    }

    public DocDto Get(int id)
    {
        var doc = _repo.Find(id);
        return _mapper.Map<DocDto>(doc);
    }

    public void Update(int id, UpdateDocDto dto)
    {
        var doc = _mapper.Map<Doc>(dto);
        _repo.Save(doc);
    }
}
