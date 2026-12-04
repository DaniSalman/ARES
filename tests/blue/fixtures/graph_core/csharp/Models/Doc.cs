using System.ComponentModel.DataAnnotations.Schema;

namespace App.Models;

[Table("docs")]
public class Doc
{
    public int Id { get; set; }
    public int OwnerId { get; set; }
    public string Body { get; set; }
}

public class DocDto
{
    public int Id { get; set; }
    public string Body { get; set; }
}

public record UpdateDocDto(string Body);
