using Microsoft.AspNetCore.Authorization;
using Microsoft.AspNetCore.Mvc;

namespace App.Controllers;

[ApiController]
[Route("api/[controller]")]
[Authorize]
public class DocsController : ControllerBase
{
    private readonly IDocService _service;

    public DocsController(IDocService service)
    {
        _service = service;
    }

    [HttpGet("{id}")]
    public ActionResult<DocDto> Get(int id)
    {
        return _service.Get(id);
    }

    [HttpPut("{id}")]
    public IActionResult Update(int id, [FromBody] UpdateDocDto dto)
    {
        _service.Update(id, dto);
        return NoContent();
    }

    [AllowAnonymous]
    [HttpGet("public/{id}")]
    public ActionResult<DocDto> GetPublic(int id)
    {
        return _service.Get(id);
    }
}
