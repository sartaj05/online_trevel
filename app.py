"""Application entry point for the Roamly travel booking app."""

from travel_app import create_app

app = create_app()


if __name__ == "__main__":
    app.run(debug=True)
