namespace App.Data;

public class AppDbContext : DbContext
{
    public DbSet<Doc> Docs { get; set; }
}

public class DocRepository : IDocRepository
{
    private readonly AppDbContext _db;

    public DocRepository(AppDbContext db)
    {
        _db = db;
    }

    public Doc Find(int id)
    {
        return _db.Docs.Find(id);
    }

    public void Save(Doc doc)
    {
        _db.Docs.Update(doc);
        _db.SaveChanges();
    }
}
