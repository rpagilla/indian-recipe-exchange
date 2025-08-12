from flask import Flask, request, jsonify, abort
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_httpauth import HTTPBasicAuth
import sqlite3, os

app = Flask(__name__)
app.secret_key = os.environ.get('FLASK_SECRET_KEY', 'unsafe-default-key-for-dev-only')
app.config['DEBUG'] = False

# --- Rate Limiting ---
limiter = Limiter(key_func=get_remote_address, default_limits=["10 per minute"])
limiter.init_app(app)

# --- Basic Auth ---
auth = HTTPBasicAuth()
users = {"admin": "secure123"}  # In production: store hashed passwords in DB

@auth.verify_password
def verify_password(username, password):
    return username in users and users[username] == password

# --- Database Setup ---
def init_db():
    conn = sqlite3.connect('recipes.db')
    c = conn.cursor()
    c.executescript('''
        CREATE TABLE IF NOT EXISTS recipes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            instructions TEXT NOT NULL,
            author TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS ingredients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS recipe_ingredients (
            recipe_id INTEGER,
            ingredient_id INTEGER,
            FOREIGN KEY(recipe_id) REFERENCES recipes(id),
            FOREIGN KEY(ingredient_id) REFERENCES ingredients(id)
        );
    ''')
    conn.commit()
    conn.close()

init_db()

# --- Helper to Handle Ingredients ---
def get_or_create_ingredient(name):
    conn = sqlite3.connect('recipes.db')
    c = conn.cursor()
    c.execute("SELECT id FROM ingredients WHERE name=?", (name.lower(),))
    row = c.fetchone()
    if row:
        conn.close()
        return row[0]
    c.execute("INSERT INTO ingredients (name) VALUES (?)", (name.lower(),))
    conn.commit()
    ing_id = c.lastrowid
    conn.close()
    return ing_id

# --- Homepage Route ---
@app.route('/')
def home():
    return jsonify({
        "message": "Welcome to the Recipe API!",
        "endpoints": {
            "GET /recipes": "List all recipes",
            "POST /recipes": "Add a new recipe (requires basic auth)",
            "GET /recipes/<id>": "Get details of a recipe",
            "GET /recipes/search?ingredients=...": "Search recipes by ingredients"
        }
    })

# --- API Endpoints ---
@app.route('/recipes', methods=['POST'])
@auth.login_required
@limiter.limit("5 per minute")
def add_recipe():
    data = request.get_json()
    required = ['name', 'ingredients', 'instructions', 'author']
    if not data or not all(f in data for f in required):
        abort(400, description="Missing recipe fields")

    conn = sqlite3.connect('recipes.db')
    c = conn.cursor()
    c.execute("INSERT INTO recipes (name, instructions, author) VALUES (?, ?, ?)",
              (data['name'], data['instructions'], data['author']))
    recipe_id = c.lastrowid

    for ing in [i.strip() for i in data['ingredients'].split(',') if i.strip()]:
        ing_id = get_or_create_ingredient(ing)
        c.execute("INSERT INTO recipe_ingredients (recipe_id, ingredient_id) VALUES (?, ?)",
                  (recipe_id, ing_id))

    conn.commit()
    conn.close()
    return jsonify({"message": "Recipe added successfully", "id": recipe_id}), 201

@app.route('/recipes', methods=['GET'])
def list_recipes():
    conn = sqlite3.connect('recipes.db')
    c = conn.cursor()
    c.execute("SELECT id, name, author FROM recipes")
    rows = c.fetchall()
    conn.close()
    return jsonify([{"id": r[0], "name": r[1], "author": r[2]} for r in rows])

@app.route('/recipes/<int:recipe_id>', methods=['GET'])
def get_recipe(recipe_id):
    conn = sqlite3.connect('recipes.db')
    c = conn.cursor()
    c.execute("SELECT id, name, instructions, author FROM recipes WHERE id=?", (recipe_id,))
    r = c.fetchone()
    if not r:
        conn.close()
        return jsonify({"message": "Recipe not found"}), 404

    c.execute('''
        SELECT ingredients.name FROM ingredients
        JOIN recipe_ingredients ON ingredients.id = recipe_ingredients.ingredient_id
        WHERE recipe_ingredients.recipe_id=?
    ''', (recipe_id,))
    ingredients = [i[0] for i in c.fetchall()]
    conn.close()

    return jsonify({
        "id": r[0], "name": r[1], "instructions": r[2],
        "author": r[3], "ingredients": ingredients
    })

@app.route('/recipes/search', methods=['GET'])
def search_recipes():
    ing_query = request.args.get('ingredients')
    if not ing_query:
        abort(400, description="Please provide ?ingredients=...")

    ing_list = [ing.strip().lower() for ing in ing_query.split(',') if ing.strip()]
    placeholders = ','.join('?' * len(ing_list))

    conn = sqlite3.connect('recipes.db')
    c = conn.cursor()
    c.execute(f'''
        SELECT DISTINCT recipes.id, recipes.name, recipes.author
        FROM recipes
        JOIN recipe_ingredients ON recipes.id = recipe_ingredients.recipe_id
        JOIN ingredients ON ingredients.id = recipe_ingredients.ingredient_id
        WHERE ingredients.name IN ({placeholders})
    ''', ing_list)
    results = c.fetchall()
    conn.close()

    return jsonify([{"id": r[0], "name": r[1], "author": r[2]} for r in results])

if __name__ == '__main__':
    app.run(ssl_context='adhoc')


