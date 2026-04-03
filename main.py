from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widgets import Footer
from backend_client import BackendClient
from ui import MainView


class Main(App):
    CSS_PATH = "retro.tcss"

    BINDINGS = [
        Binding("ctrl+d", "toggle_dark", "Toggle dark mode"),
    ]

    def compose(self) -> ComposeResult:
        yield MainView()
        yield Footer()

    def action_toggle_dark(self) -> None:
        self.theme = (
            "textual-dark" if self.theme == "textual-light" else "textual-light"
        )

    def on_mount(self) -> None:
        self.title = "RETRO LIVINGROOM"
        self.sub_title = "NAME YOUR GAME"
        client = BackendClient()
        if not client.is_server_running():
            self.query_one(MainView).update_status(
                "◼ WARNING: Backend offline  |  Start server at localhost:8080"
            )


if __name__ == "__main__":
    app = Main()
    app.run()
