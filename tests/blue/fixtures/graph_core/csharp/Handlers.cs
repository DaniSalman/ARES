public static class Handlers
{
    public static IResult UpdateDoc(int id, UpdateDocDto dto, IDocService service)
    {
        service.Update(id, dto);
        return Results.NoContent();
    }

    public static IResult DeleteDoc(int id)
    {
        return Results.NoContent();
    }
}
