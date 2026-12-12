import typer
app = typer.Typer(help="viral-novel-radar")


@app.command()
def discover(query: str = "review truyện chữ", limit: int = 20):
    """Tìm video viral (cần YOUTUBE_API_KEY)."""
    typer.echo(f"TODO: nối YouTube.search('{query}', {limit}) với Store")


if __name__ == "__main__":
    app()
