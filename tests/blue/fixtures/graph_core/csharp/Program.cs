var builder = WebApplication.CreateBuilder(args);
var app = builder.Build();

app.MapGet("/health", () => "ok");
var api = app.MapGroup("/v2").RequireAuthorization();
api.MapPut("/docs/{id}", Handlers.UpdateDoc);
app.MapDelete("/admin/docs/{id}", Handlers.DeleteDoc).RequireAuthorization("Admin");
app.Run();
