
import os
import io
import csv
import smtplib
import requests

from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr

from dotenv import load_dotenv

from flask import (
    Flask, render_template, request, redirect,
    url_for, flash, session, Response, abort
)

import psycopg2
from psycopg2.extras import RealDictCursor


# ==========================================
# 1. KONFIGURASI APLIKASI
# ==========================================

load_dotenv()

print("LOKASI APP:", os.path.abspath(__file__))
print("LOKASI ENV:", os.path.exists(".env"))
print("DATABASE TERBACA:", bool(os.getenv("DATABASE_URL")))

app = Flask(__name__)

app.secret_key = os.environ.get(
    "SECRET_KEY",
    "ganti-dengan-secret-key-yang-aman"
)

MAX_PDF_BYTES = 5 * 1024 * 1024

# Konfigurasi Gmail SMTP
SMTP_EMAIL = os.environ.get("SMTP_EMAIL")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD")
SMTP_SERVER = os.environ.get("SMTP_SERVER", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", 587))

# Konfigurasi Telegram
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")

# Konfigurasi Admin
ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "admin")
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "syariah123")

# Koneksi Neon PostgreSQL
DATABASE_URL = os.environ.get("DATABASE_URL")


# ==========================================
# 2. KONEKSI DATABASE
# ==========================================

def get_db_connection():

    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL belum dikonfigurasi!")

    return psycopg2.connect(
        DATABASE_URL,
        cursor_factory=RealDictCursor
    )


# ==========================================
# 3. INISIALISASI DATABASE
# ==========================================

def init_db():

    conn = get_db_connection()
    cursor = conn.cursor()

    try:

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS rooms (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL
            )
        """)

        cursor.execute("""
            CREATE TABLE IF NOT EXISTS bookings (
                id SERIAL PRIMARY KEY,
                room_id TEXT NOT NULL REFERENCES rooms(id)
                    ON DELETE CASCADE,

                borrower_name TEXT NOT NULL,
                organization TEXT NOT NULL,

                email TEXT,
                whatsapp TEXT,

                booking_date TEXT NOT NULL,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                purpose TEXT NOT NULL,

                pdf_path TEXT NOT NULL,
                pdf_filename TEXT,
                pdf_mimetype TEXT DEFAULT 'application/pdf',
                pdf_data BYTEA,

                status TEXT DEFAULT 'Pending',
                admin_note TEXT
            )
        """)

        # Migrasi database lama
        cursor.execute("""
            ALTER TABLE bookings
            ADD COLUMN IF NOT EXISTS email TEXT
        """)

        # Kolom WhatsApp lama dibuat opsional
        cursor.execute("""
            ALTER TABLE bookings
            ALTER COLUMN whatsapp DROP NOT NULL
        """)

        rooms_data = [
            ('aula', 'Aula Utama', 'Aula'),
            ('meeting-room', 'Meeting Room', 'Meeting'),
            ('podcast', 'Podcast Studio', 'Podcast'),
            ('mootcourt-1', 'Moot Court 1', 'Moot Court'),
            ('mootcourt-2', 'Moot Court 2', 'Moot Court'),
            ('mootcourt-3', 'Moot Court 3', 'Moot Court'),
            ('mootcourt-4', 'Moot Court 4', 'Moot Court'),
            ('mootcourt-5', 'Moot Court 5', 'Moot Court'),
            ('minibank-1', 'Mini Bank 1', 'Mini Bank'),
            ('minibank-2', 'Mini Bank 2', 'Mini Bank'),
            ('minibank-3', 'Mini Bank 3', 'Mini Bank')
        ]

        for room in rooms_data:

            cursor.execute("""
                INSERT INTO rooms (id, name, category)
                VALUES (%s, %s, %s)
                ON CONFLICT (id) DO UPDATE
                SET name = EXCLUDED.name,
                    category = EXCLUDED.category
            """, room)

        conn.commit()

        print("Database berhasil diinisialisasi!")

    except Exception:

        conn.rollback()
        raise

    finally:

        cursor.close()
        conn.close()


try:

    init_db()

except Exception as e:

    print("Peringatan init_db:", e)


# ==========================================
# 4. FUNGSI PENGIRIMAN EMAIL
# ==========================================

def send_email(penerima, subjek, isi):

    if not SMTP_EMAIL or not SMTP_PASSWORD:

        print("Konfigurasi SMTP belum lengkap!")
        return False

    try:

        msg = EmailMessage()

        msg["Subject"] = subjek

        msg["From"] = formataddr((
            "Admin Fakultas Syariah",
            SMTP_EMAIL
        ))

        msg["To"] = penerima

        msg.set_content(isi)

        with smtplib.SMTP(
            SMTP_SERVER,
            SMTP_PORT,
            timeout=20
        ) as server:

            server.ehlo()
            server.starttls()
            server.ehlo()

            server.login(
                SMTP_EMAIL,
                SMTP_PASSWORD
            )

            server.send_message(msg)

        print(f"Email berhasil dikirim ke {penerima}")

        return True

    except Exception as e:

        print("Gagal mengirim email:", e)
        return False


# ==========================================
# 5. FUNGSI PENGIRIMAN NOTIFIKASI TELEGRAM
# ==========================================

def send_telegram_message(message):

    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:

        print("Konfigurasi Telegram belum lengkap!")
        return False

    url = (
        f"https://api.telegram.org/bot"
        f"{TELEGRAM_BOT_TOKEN}/sendMessage"
    )

    try:

        response = requests.post(
            url,
            data={
                "chat_id": TELEGRAM_CHAT_ID,
                "text": message
            },
            timeout=15
        )

        result = response.json()

        if not response.ok or not result.get("ok"):

            print("Gagal mengirim Telegram:", result)
            return False

        print("Notifikasi Telegram berhasil dikirim!")

        return True

    except requests.RequestException as e:

        print("Gagal mengirim Telegram:", e)
        return False

    except ValueError as e:

        print("Respons Telegram tidak valid:", e)
        return False


# ==========================================
# 6. LANDING PAGE
# ==========================================

@app.route('/')
def index():

    conn = get_db_connection()
    cursor = conn.cursor()

    try:

        cursor.execute("SELECT * FROM rooms ORDER BY id")
        rooms = cursor.fetchall()

    finally:

        cursor.close()
        conn.close()

    return render_template(
        'index.html',
        rooms=rooms
    )


# ==========================================
# 7. MEMBUKA FILE PDF
# ==========================================

@app.route('/uploads/<filename>')
def uploaded_file(filename):

    conn = get_db_connection()
    cursor = conn.cursor()

    try:

        cursor.execute("""
            SELECT pdf_filename, pdf_mimetype, pdf_data
            FROM bookings
            WHERE pdf_filename = %s OR pdf_path = %s
            ORDER BY id DESC
            LIMIT 1
        """, (filename, filename))

        row = cursor.fetchone()

    finally:

        cursor.close()
        conn.close()

    if not row or not row['pdf_data']:
        abort(404)

    return Response(
        bytes(row['pdf_data']),
        mimetype=row['pdf_mimetype'] or 'application/pdf',
        headers={
            'Content-Disposition':
                f'inline; filename="{row["pdf_filename"] or filename}"'
        }
    )


# ==========================================
# 8. FORM PEMINJAMAN RUANGAN
# ==========================================

@app.route('/book/<room_id>', methods=['GET', 'POST'])
def book(room_id):

    conn = get_db_connection()
    cursor = conn.cursor()

    try:

        cursor.execute(
            "SELECT * FROM rooms WHERE id = %s",
            (room_id,)
        )

        room = cursor.fetchone()

        if not room:
            abort(404)

        if request.method == 'POST':

            borrower_name = request.form.get(
                'borrower_name', ''
            ).strip()

            organization = request.form.get(
                'organization', ''
            ).strip()

            email = request.form.get(
                'email', ''
            ).strip()

            booking_date = request.form.get(
                'booking_date', ''
            )

            start_time = request.form.get(
                'start_time', ''
            )

            end_time = request.form.get(
                'end_time', ''
            )

            purpose = request.form.get(
                'purpose', ''
            ).strip()

            file = request.files.get('pdf_file')

            # Validasi data
            if not all([
                borrower_name,
                organization,
                email,
                booking_date,
                start_time,
                end_time,
                purpose
            ]):

                flash(
                    'Semua data wajib diisi!',
                    'danger'
                )

                return redirect(url_for(
                    'book', room_id=room_id
                ))

            if '@' not in email or email.startswith('@'):

                flash(
                    'Alamat email tidak valid!',
                    'danger'
                )

                return redirect(url_for(
                    'book', room_id=room_id
                ))

            if start_time >= end_time:

                flash(
                    'Jam selesai harus lebih besar dari jam mulai!',
                    'danger'
                )

                return redirect(url_for(
                    'book', room_id=room_id
                ))

            # Pemeriksaan bentrok jadwal
            cursor.execute("""
                SELECT id
                FROM bookings
                WHERE room_id = %s
                AND booking_date = %s
                AND status = 'Approved'
                AND start_time < %s
                AND end_time > %s
                LIMIT 1
            """, (
                room_id,
                booking_date,
                end_time,
                start_time
            ))

            conflict = cursor.fetchone()

            if conflict:

                flash(
                    'Gagal: Waktu tersebut sudah terisi '
                    'oleh peminjaman lain yang disetujui!',
                    'danger'
                )

                return redirect(url_for(
                    'book', room_id=room_id
                ))

            # Validasi file PDF
            if not file or not file.filename:

                flash(
                    'Silakan unggah file PDF!',
                    'danger'
                )

                return redirect(url_for(
                    'book', room_id=room_id
                ))

            if not file.filename.lower().endswith('.pdf'):

                flash(
                    'File harus berformat PDF!',
                    'danger'
                )

                return redirect(url_for(
                    'book', room_id=room_id
                ))

            pdf_bytes = file.read()

            if not pdf_bytes:

                flash(
                    'File PDF kosong!',
                    'danger'
                )

                return redirect(url_for(
                    'book', room_id=room_id
                ))

            if len(pdf_bytes) > MAX_PDF_BYTES:

                flash(
                    'Ukuran file PDF maksimal 5 MB!',
                    'danger'
                )

                return redirect(url_for(
                    'book', room_id=room_id
                ))

            if not pdf_bytes.startswith(b'%PDF-'):

                flash(
                    'File yang diunggah bukan PDF yang valid!',
                    'danger'
                )

                return redirect(url_for(
                    'book', room_id=room_id
                ))

            filename = (
                f"{datetime.now().strftime('%Y%m%d%H%M%S%f')}"
                f"_{room_id}.pdf"
            )

            cursor.execute("""
                INSERT INTO bookings
                (
                    room_id,
                    borrower_name,
                    organization,
                    email,
                    booking_date,
                    start_time,
                    end_time,
                    purpose,
                    pdf_path,
                    pdf_filename,
                    pdf_mimetype,
                    pdf_data
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s
                )
            """, (
                room_id,
                borrower_name,
                organization,
                email,
                booking_date,
                start_time,
                end_time,
                purpose,
                filename,
                filename,
                'application/pdf',
                psycopg2.Binary(pdf_bytes)
            ))

            # Simpan booking terlebih dahulu
            conn.commit()

            # ==================================
            # NOTIFIKASI TELEGRAM KE ADMIN
            # ==================================

            telegram_message = (
                "🔔 PENGAJUAN PEMINJAMAN RUANGAN BARU\n"
                "━━━━━━━━━━━━━━━━━━\n"
                f"Nama: {borrower_name}\n"
                f"Organisasi: {organization}\n"
                f"Ruangan: {room['name']}\n"
                f"Tanggal: {booking_date}\n"
                f"Waktu: {start_time} - {end_time}\n"
                f"Keperluan: {purpose}\n"
                f"Email: {email}\n"
                "━━━━━━━━━━━━━━━━━━\n"
                "Status: MENUNGGU VERIFIKASI ADMIN"
            )

            send_telegram_message(telegram_message)

            flash(
                'Pengajuan berhasil dikirim! '
                'Menunggu verifikasi admin.',
                'success'
            )

            return redirect(url_for(
                'book', room_id=room_id
            ))

        # Menampilkan jadwal peminjaman
        cursor.execute("""
            SELECT
                booking_date,
                start_time,
                end_time,
                status,
                organization
            FROM bookings
            WHERE room_id = %s
            AND status IN ('Approved', 'Pending')
            ORDER BY booking_date DESC, start_time ASC
        """, (room_id,))

        bookings = cursor.fetchall()

    finally:

        cursor.close()
        conn.close()

    return render_template(
        'book.html',
        room=room,
        bookings=bookings
    )


# ==========================================
# 9. LOGIN ADMIN
# ==========================================

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():

    error_html = ""

    if request.method == 'POST':

        username = request.form.get('username', '')
        password = request.form.get('password', '')

        if (
            username == ADMIN_USERNAME
            and password == ADMIN_PASSWORD
        ):

            session.clear()
            session['admin_logged_in'] = True

            return redirect(url_for('admin'))

        else:

            error_html = """
            <div class="alert alert-danger text-center py-2 mb-3"
            style="font-size: 13px;">
                Username atau Password salah!
            </div>
            """

    return f'''
    <!DOCTYPE html>
    <html lang="id">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <title>Login Admin - Peminjaman Ruangan</title>

        <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.0/dist/css/bootstrap.min.css"
        rel="stylesheet">
    </head>

    <body class="bg-light d-flex align-items-center justify-content-center vh-100">

        <div class="card shadow p-4" style="width: 350px;">

            <h4 class="text-center mb-3">Login Admin</h4>

            {error_html}

            <form method="POST">

                <div class="mb-3">
                    <label class="form-label">Username</label>
                    <input type="text" name="username"
                    class="form-control" required>
                </div>

                <div class="mb-3">
                    <label class="form-label">Password</label>
                    <input type="password" name="password"
                    class="form-control" required>
                </div>

                <button type="submit"
                class="btn btn-primary w-100">
                    Masuk
                </button>

            </form>
        </div>

    </body>
    </html>
    '''


# ==========================================
# 10. LOGOUT ADMIN
# ==========================================

@app.route('/admin/logout')
def admin_logout():

    session.clear()

    return redirect(url_for('admin_login'))


# ==========================================
# 11. RESET DATA PEMINJAMAN
# ==========================================

@app.route('/admin/reset', methods=['POST'])
def admin_reset():

    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))

    conn = get_db_connection()
    cursor = conn.cursor()

    try:

        cursor.execute("DELETE FROM bookings")
        conn.commit()

        flash(
            'Data peminjaman dan seluruh file lampiran berhasil di-reset!',
            'success'
        )

    finally:

        cursor.close()
        conn.close()

    return redirect(url_for('admin'))


# ==========================================
# 12. EKSPOR LAPORAN CSV
# ==========================================

@app.route('/admin/export_csv')
def export_csv():

    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))

    conn = get_db_connection()
    cursor = conn.cursor()

    try:

        cursor.execute("""
            SELECT
                b.id,
                r.name AS room_name,
                b.borrower_name,
                b.organization,
                b.email,
                b.booking_date,
                b.start_time,
                b.end_time,
                b.purpose,
                b.status,
                b.admin_note
            FROM bookings b
            JOIN rooms r ON b.room_id = r.id
            ORDER BY b.id DESC
        """)

        requests_list = cursor.fetchall()

    finally:

        cursor.close()
        conn.close()

    output = io.StringIO()

    # Agar Excel membaca karakter UTF-8
    output.write('\ufeff')

    writer = csv.writer(
        output,
        delimiter=';',
        quoting=csv.QUOTE_MINIMAL
    )

    writer.writerow([
        'ID Peminjaman',
        'Ruangan',
        'Nama Peminjam',
        'Organisasi/Ormawa',
        'Email',
        'Tanggal Pinjam',
        'Jam Mulai',
        'Jam Selesai',
        'Keperluan',
        'Status',
        'Catatan Admin'
    ])

    for row in requests_list:

        writer.writerow([
            row['id'],
            row['room_name'],
            row['borrower_name'],
            row['organization'],
            row['email'] or '-',
            row['booking_date'],
            row['start_time'],
            row['end_time'],
            row['purpose'],
            row['status'],
            row['admin_note'] or '-'
        ])

    output.seek(0)

    filename = (
        "Laporan_Peminjaman_Ruangan_"
        f"{datetime.now().strftime('%Y%m%d_%H%M')}.csv"
    )

    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={
            "Content-Disposition":
                f"attachment; filename={filename}"
        }
    )


# ==========================================
# 13. DASHBOARD ADMIN & VERIFIKASI
# ==========================================

@app.route('/admin', methods=['GET', 'POST'])
def admin():

    if not session.get('admin_logged_in'):
        return redirect(url_for('admin_login'))

    conn = get_db_connection()
    cursor = conn.cursor()

    try:

        if request.method == 'POST':

            booking_id = request.form.get('booking_id')
            action = request.form.get('action')

            admin_note = request.form.get(
                'admin_note', ''
            ).strip()

            # Validasi status
            allowed_actions = [
                'Approved',
                'Rejected',
                'Revision'
            ]

            if action not in allowed_actions:
                abort(400)

            # Ambil data peminjaman
            cursor.execute("""
                SELECT
                    b.*,
                    r.name AS room_name
                FROM bookings b
                JOIN rooms r ON b.room_id = r.id
                WHERE b.id = %s
            """, (booking_id,))

            booking_data = cursor.fetchone()

            if not booking_data:

                flash(
                    'Data peminjaman tidak ditemukan!',
                    'danger'
                )

                return redirect(url_for('admin'))

            # Periksa bentrok ketika menyetujui
            if action == 'Approved':

                cursor.execute("""
                    SELECT id
                    FROM bookings
                    WHERE room_id = %s
                    AND booking_date = %s
                    AND status = 'Approved'
                    AND id != %s
                    AND start_time < %s
                    AND end_time > %s
                    LIMIT 1
                """, (
                    booking_data['room_id'],
                    booking_data['booking_date'],
                    booking_id,
                    booking_data['end_time'],
                    booking_data['start_time']
                ))

                conflict = cursor.fetchone()

                if conflict:

                    flash(
                        'Tidak dapat menyetujui pengajuan. '
                        'Jadwal berbenturan dengan peminjaman lain!',
                        'danger'
                    )

                    return redirect(url_for('admin'))

            # Update status peminjaman
            cursor.execute("""
                UPDATE bookings
                SET status = %s,
                    admin_note = %s
                WHERE id = %s
            """, (
                action,
                admin_note,
                booking_id
            ))

            conn.commit()

            # ==================================
            # PENGIRIMAN NOTIFIKASI EMAIL
            # ==================================

            email_penerima = booking_data['email']

            name = booking_data['borrower_name']
            room = booking_data['room_name']
            date = booking_data['booking_date']
            start = booking_data['start_time']
            end = booking_data['end_time']
            organization = booking_data['organization']

            subject = None
            message = None

            if action == 'Approved':

                subject = "Peminjaman Ruangan Disetujui"

                message = f"""
Halo {name},

Pengajuan peminjaman ruangan Anda telah DISETUJUI.

Berikut detail peminjaman:

Nama Peminjam : {name}
Organisasi    : {organization}
Ruangan       : {room}
Tanggal       : {date}
Jam           : {start} - {end}

Status: APPROVED

Silakan gunakan ruangan sesuai jadwal
yang telah disetujui dan jaga fasilitas
ruangan dengan tertib.

Terima kasih.

Admin Fakultas Syariah
"""

            elif action == 'Rejected':

                subject = "Peminjaman Ruangan Ditolak"

                message = f"""
Halo {name},

Mohon maaf, pengajuan peminjaman ruangan
Anda DITOLAK oleh Admin Fakultas Syariah.

Berikut detail pengajuan:

Ruangan : {room}
Tanggal : {date}
Jam     : {start} - {end}

Catatan Admin:

{admin_note or 'Tidak ada catatan dari admin.'}

Silakan hubungi bagian administrasi
untuk informasi lebih lanjut.

Terima kasih.

Admin Fakultas Syariah
"""

            elif action == 'Revision':

                subject = "Revisi Pengajuan Peminjaman Ruangan"

                message = f"""
Halo {name},

Pengajuan peminjaman ruangan Anda
MEMBUTUHKAN REVISI.

Berikut detail pengajuan:

Ruangan : {room}
Tanggal : {date}
Jam     : {start} - {end}

Catatan Perbaikan:

{admin_note or 'Silakan periksa kembali data pengajuan Anda.'}

Silakan lakukan penyesuaian sesuai
catatan yang diberikan oleh admin.

Terima kasih.

Admin Fakultas Syariah
"""

            # Kirim email
            if subject and message:

                if email_penerima:

                    email_terkirim = send_email(
                        email_penerima,
                        subject,
                        message
                    )

                    if email_terkirim:

                        flash(
                            f'Status ID #{booking_id} berhasil diperbarui '
                            'dan email notifikasi berhasil dikirim!',
                            'success'
                        )

                    else:

                        flash(
                            f'Status ID #{booking_id} berhasil diperbarui, '
                            'tetapi email gagal dikirim. Periksa konfigurasi SMTP.',
                            'warning'
                        )

                else:

                    flash(
                        f'Status ID #{booking_id} berhasil diperbarui, '
                        'tetapi peminjam belum memiliki alamat email.',
                        'warning'
                    )

        # ==================================
        # MENAMPILKAN DATA DASHBOARD
        # ==================================

        cursor.execute("""
            SELECT
                b.*,
                r.name AS room_name
            FROM bookings b
            JOIN rooms r ON b.room_id = r.id
            ORDER BY b.id DESC
        """)

        requests_list = cursor.fetchall()

        # Jumlah Pending
        cursor.execute("""
            SELECT COUNT(*) AS cnt
            FROM bookings
            WHERE status = 'Pending'
        """)

        total_pending = cursor.fetchone()['cnt']

        # Jumlah Approved
        cursor.execute("""
            SELECT COUNT(*) AS cnt
            FROM bookings
            WHERE status = 'Approved'
        """)

        total_approved = cursor.fetchone()['cnt']

        # Jumlah Rejected dan Revision
        cursor.execute("""
            SELECT COUNT(*) AS cnt
            FROM bookings
            WHERE status IN ('Rejected', 'Revision')
        """)

        total_rejected_revision = cursor.fetchone()['cnt']

    finally:

        cursor.close()
        conn.close()

    return render_template(
        'admin.html',
        requests=requests_list,
        pending_count=total_pending,
        approved_count=total_approved,
        rejected_count=total_rejected_revision
    )


# ==========================================
# 14. MENJALANKAN APLIKASI
# ==========================================

if __name__ == '__main__':

    print("=" * 50)
    print("APLIKASI PEMINJAMAN RUANGAN FAKULTAS SYARIAH")
    print("- Link Utama (User)  : http://127.0.0.1:5000/")
    print("- Link Admin (Panel) : http://127.0.0.1:5000/admin")
    print("- Notifikasi         : EMAIL SMTP + TELEGRAM")
    print("=" * 50)

    port = int(os.environ.get("PORT", 5000))

    app.run(
        debug=False,
        host="0.0.0.0",
        port=port
    )
