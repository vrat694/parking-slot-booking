
import sqlite3, os
from flask import Flask, render_template, request, redirect, url_for, flash, session, g
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime, date

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get("SECRET_KEY", "dev-secret-key")
app.config['DATABASE'] = os.path.join(app.root_path, 'parking.db')

def get_db():
    if 'db' not in g:
        g.db = sqlite3.connect(app.config['DATABASE'])
        g.db.row_factory = sqlite3.Row
    return g.db

@app.teardown_appcontext
def close_db(exc):
    db = g.pop('db', None)
    if db is not None:
        db.close()

def init_db():
    db = get_db()
    db.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        email TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        is_admin INTEGER DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS locations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        address TEXT,
        total_slots INTEGER DEFAULT 0,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS slots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        location_id INTEGER NOT NULL,
        slot_number TEXT NOT NULL,
        is_active INTEGER DEFAULT 1,
        created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS bookings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        slot_id INTEGER NOT NULL,
        date TEXT NOT NULL,
        start_time TEXT NOT NULL,
        end_time TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """)
    db.commit()

    # 👉 Insert default locations only if database is empty
    cur = db.execute("SELECT COUNT(*) as c FROM locations")
    if cur.fetchone()["c"] == 0:
        default_locations = [
            ("CG Road Parking", "Ahmedabad CG Road, near Law Garden", 20),
            ("Maninagar Parking", "Ahmedabad Maninagar Railway Station Area", 15),
            ("SG Highway Parking", "Ahmedabad SG Highway, near ISKCON", 25),
            ("Paldi Parking", "Ahmedabad Paldi Cross Road", 10),
        ]
        for name, addr, total in default_locations:
            cur = db.execute(
                "INSERT INTO locations (name,address,total_slots,created_at) VALUES (?,?,?,?)",
                (name, addr, total, datetime.utcnow().isoformat()),
            )
            loc_id = cur.lastrowid
            # auto create slots
            for i in range(1, total + 1):
                db.execute(
                    "INSERT INTO slots (location_id,slot_number,created_at) VALUES (?,?,?)",
                    (loc_id, str(i), datetime.utcnow().isoformat()),
                )
    db.commit()
@app.before_request
def before_request():
    if not os.path.exists(app.config['DATABASE']):
        open(app.config['DATABASE'], 'a').close()
    init_db()

def current_user():
    if 'user_id' in session:
        db = get_db()
        cur = db.execute("SELECT id,name,email,is_admin FROM users WHERE id=?", (session['user_id'],))
        return cur.fetchone()
    return None

def login_required(f):
    from functools import wraps
    @wraps(f)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            flash("Please login.", "warning")
            return redirect(url_for('login', next=request.path))
        return f(*args, **kwargs)
    return wrapped

def admin_required(f):
    from functools import wraps
    @wraps(f)
    def wrapped(*args, **kwargs):
        user = current_user()
        if not user or user['is_admin']!=1:
            flash("Admin access required.", "danger")
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return wrapped

@app.route('/')
def index():
    return render_template('index.html', user=current_user())

@app.route('/register', methods=['GET','POST'])
def register():
    if request.method=='POST':
        name = request.form.get('name','').strip()
        email = request.form.get('email','').strip().lower()
        password = request.form.get('password','')
        if not name or not email or not password:
            flash("All fields required.", "danger"); return render_template('register.html')
        db = get_db()
        try:
            db.execute("INSERT INTO users (name,email,password_hash,created_at) VALUES (?,?,?,?)",
                       (name,email,generate_password_hash(password), datetime.utcnow().isoformat()))
            db.commit()
            flash("Registered! Please login.", "success")
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash("Email already used.", "danger")
    return render_template('register.html')

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method=='POST':
        email = request.form.get('email','').strip().lower()
        password = request.form.get('password','')
        db = get_db()
        cur = db.execute("SELECT id,password_hash FROM users WHERE email=?", (email,))
        user = cur.fetchone()
        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            flash("Logged in.", "success"); return redirect(url_for('browse_locations'))
        flash("Invalid credentials.", "danger")
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear(); flash("Logged out.", "info"); return redirect(url_for('index'))

@app.route('/locations')
def browse_locations():
    db = get_db()
    cur = db.execute("SELECT l.*, (SELECT COUNT(*) FROM slots s WHERE s.location_id=l.id AND s.is_active=1) as active_slots FROM locations l ORDER BY l.name")
    locations = cur.fetchall()
    return render_template('locations.html', locations=locations, user=current_user())

@app.route('/locations/<int:loc_id>')
def view_location(loc_id):
    db = get_db()
    cur = db.execute("SELECT * FROM locations WHERE id=?", (loc_id,))
    loc = cur.fetchone()
    if not loc:
        flash("Location not found.", "warning"); return redirect(url_for('browse_locations'))
    cur = db.execute("SELECT * FROM slots WHERE location_id=? AND is_active=1 ORDER BY slot_number", (loc_id,))
    slots = cur.fetchall()
    return render_template('location.html', loc=loc, slots=slots, user=current_user())

@app.route('/book/<int:slot_id>', methods=['GET','POST'])
@login_required
def book_slot(slot_id):
    db = get_db()
    cur = db.execute("SELECT s.*, l.name as location_name FROM slots s JOIN locations l ON s.location_id=l.id WHERE s.id=? AND s.is_active=1", (slot_id,))
    slot = cur.fetchone()
    if not slot:
        flash("Slot unavailable.", "warning"); return redirect(url_for('browse_locations'))
    if request.method=='POST':
        date_str = request.form.get('date')
        start = request.form.get('start_time')
        end = request.form.get('end_time')
        if not date_str or not start or not end:
            flash("All fields required.", "danger"); return render_template('book.html', slot=slot)
        dbcur = db.execute("SELECT * FROM bookings WHERE slot_id=? AND date=?", (slot_id, date_str))
        existing = dbcur.fetchall()
        def to_minutes(t):
            h,m = map(int,t.split(':')); return h*60+m
        s_m = to_minutes(start); e_m = to_minutes(end)
        for ex in existing:
            exs = to_minutes(ex['start_time']); exe = to_minutes(ex['end_time'])
            if not (e_m <= exs or s_m >= exe):
                flash("Time overlap with existing booking.", "danger"); return render_template('book.html', slot=slot)
        db.execute("INSERT INTO bookings (user_id,slot_id,date,start_time,end_time,created_at) VALUES (?,?,?,?,?,?)",
                   (session['user_id'], slot_id, date_str, start, end, datetime.utcnow().isoformat()))
        db.commit(); flash("Booking confirmed.", "success"); return redirect(url_for('my_bookings'))
    default_date = date.today().isoformat()
    return render_template('book.html', slot=slot, default_date=default_date)

@app.route('/my-bookings')
@login_required
def my_bookings():
    db = get_db()
    cur = db.execute('SELECT b.*, s.slot_number, l.name as location_name FROM bookings b JOIN slots s ON b.slot_id=s.id JOIN locations l ON s.location_id=l.id WHERE b.user_id=? ORDER BY date DESC, start_time', (session['user_id'],))
    bookings = cur.fetchall()
    return render_template('my_bookings.html', bookings=bookings, user=current_user())

@app.route('/booking/<int:bid>/cancel', methods=['POST'])
@login_required
def cancel_booking(bid):
    db = get_db()
    db.execute("DELETE FROM bookings WHERE id=? AND user_id=?", (bid, session['user_id']))
    db.commit(); flash("Booking cancelled.", "info"); return redirect(url_for('my_bookings'))

@app.route('/admin')
@admin_required
def admin_index():
    db = get_db()
    locs = db.execute("SELECT * FROM locations ORDER BY name").fetchall()
    return render_template('admin/index.html', locations=locs, user=current_user())

@app.route('/admin/locations/new', methods=['GET','POST'])
@admin_required
def admin_new_location():
    if request.method=='POST':
        name = request.form.get('name','').strip(); address = request.form.get('address','').strip()
        total = int(request.form.get('total_slots') or 0)
        db = get_db()
        cur = db.execute("INSERT INTO locations (name,address,total_slots,created_at) VALUES (?,?,?,?)",
                         (name,address,total, datetime.utcnow().isoformat()))
        loc_id = cur.lastrowid
        for i in range(1, total+1):
            db.execute("INSERT INTO slots (location_id,slot_number,created_at) VALUES (?,?,?)", (loc_id, str(i), datetime.utcnow().isoformat()))
        db.commit(); flash("Location and slots created.", "success"); return redirect(url_for('admin_index'))
    return render_template('admin/new_location.html', user=current_user())

@app.route('/admin/locations/<int:loc_id>/slots')
@admin_required
def admin_view_slots(loc_id):
    db = get_db()
    loc = db.execute("SELECT * FROM locations WHERE id=?", (loc_id,)).fetchone()
    slots = db.execute("SELECT * FROM slots WHERE location_id=? ORDER BY slot_number", (loc_id,)).fetchall()
    return render_template('admin/slots.html', loc=loc, slots=slots, user=current_user())

@app.route('/admin/slots/<int:slot_id>/toggle', methods=['POST'])
@admin_required
def admin_toggle_slot(slot_id):
    db = get_db()
    cur = db.execute("SELECT is_active FROM slots WHERE id=?", (slot_id,))
    row = cur.fetchone()
    if row:
        new = 0 if row['is_active']==1 else 1
        db.execute("UPDATE slots SET is_active=? WHERE id=?", (new, slot_id)); db.commit()
        flash("Slot status updated.", "success")
    return redirect(request.referrer or url_for('admin_index'))

if __name__=='__main__':
    app.run(debug=True)
