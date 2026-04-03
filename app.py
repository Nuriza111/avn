from flask import Flask, render_template, request, redirect, url_for, session, flash, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import pyodbc
import os
from datetime import datetime

app = Flask(__name__)
app.secret_key = "super_secret_key_123"

# ----------------------------
# НАСТРОЙКА SQL SERVER
# ----------------------------
DB_CONFIG = {
    "server": r"WIN-S89ODJQSLAP",
    "database": "StudentProjectDB",
    "driver": "ODBC Driver 11 for SQL Server",
    "trusted_connection": "yes"
}

UPLOAD_FOLDER = os.path.join("static", "uploads")
app.config["UPLOAD_FOLDER"] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def get_connection():
    conn_str = (
        f"DRIVER={{{DB_CONFIG['driver']}}};"
        f"SERVER={DB_CONFIG['server']};"
        f"DATABASE={DB_CONFIG['database']};"
        f"Trusted_Connection={DB_CONFIG['trusted_connection']};"
    )
    return pyodbc.connect(conn_str)


# ----------------------------
# СОЗДАНИЕ НЕДОСТАЮЩИХ ТАБЛИЦ
# ----------------------------
def init_extra_tables():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
    IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[Materials]') AND type in (N'U'))
    BEGIN
        CREATE TABLE Materials (
            MaterialID INT IDENTITY(1,1) PRIMARY KEY,
            Title NVARCHAR(255) NOT NULL,
            Description NVARCHAR(500) NULL,
            FileName NVARCHAR(255) NULL,
            SubjectID INT NOT NULL,
            TeacherID INT NOT NULL,
            UploadDate DATETIME DEFAULT GETDATE()
        )
    END
    """)

    cursor.execute("""
    IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[Enrollments]') AND type in (N'U'))
    BEGIN
        CREATE TABLE Enrollments (
            EnrollmentID INT IDENTITY(1,1) PRIMARY KEY,
            StudentID INT NOT NULL,
            SubjectID INT NOT NULL,
            RegDate DATETIME DEFAULT GETDATE()
        )
    END
    """)

    cursor.execute("""
    IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[Attendance]') AND type in (N'U'))
    BEGIN
        CREATE TABLE Attendance (
            AttendanceID INT IDENTITY(1,1) PRIMARY KEY,
            StudentID INT NOT NULL,
            SubjectID INT NOT NULL,
            TeacherID INT NOT NULL,
            LessonDate DATE NOT NULL,
            Status NVARCHAR(20) NOT NULL
        )
    END
    """)

    cursor.execute("""
    IF NOT EXISTS (SELECT * FROM sys.objects WHERE object_id = OBJECT_ID(N'[dbo].[Tests]') AND type in (N'U'))
    BEGIN
        CREATE TABLE Tests (
            TestID INT IDENTITY(1,1) PRIMARY KEY,
            Title NVARCHAR(255) NOT NULL,
            SubjectID INT NOT NULL,
            TeacherID INT NOT NULL,
            Description NVARCHAR(500) NULL,
            CreatedAt DATETIME DEFAULT GETDATE()
        )
    END
    """)

    conn.commit()
    conn.close()


# ----------------------------
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ----------------------------
def get_role_id(role_name):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT RoleID FROM Roles WHERE RoleName = ?", role_name)
    row = cursor.fetchone()

    if not row:
        cursor.execute("INSERT INTO Roles (RoleName) VALUES (?)", role_name)
        conn.commit()
        cursor.execute("SELECT RoleID FROM Roles WHERE RoleName = ?", role_name)
        row = cursor.fetchone()

    conn.close()
    return row[0]


def get_current_user():
    if "user_id" not in session:
        return None

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT u.UserID, u.FullName, u.Email, r.RoleName
        FROM Users u
        JOIN Roles r ON u.RoleID = r.RoleID
        WHERE u.UserID = ?
    """, session["user_id"])
    user = cursor.fetchone()
    conn.close()
    return user


def login_required(role=None):
    def decorator(func):
        def wrapper(*args, **kwargs):
            if "user_id" not in session:
                flash("Сначала войдите в систему.")
                return redirect(url_for("login"))

            user = get_current_user()
            if not user:
                session.clear()
                return redirect(url_for("login"))

            if role and user[3].lower() != role.lower():
                flash("У вас нет доступа к этой странице.")
                return redirect(url_for("dashboard"))

            return func(*args, **kwargs)
        wrapper.__name__ = func.__name__
        return wrapper
    return decorator

def get_layout_context():
    if "user_id" not in session:
        return {}

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT u.FullName, r.RoleName
        FROM Users u
        JOIN Roles r ON u.RoleID = r.RoleID
        WHERE u.UserID = ?
    """, session["user_id"])
    user = cursor.fetchone()

    result = {
        "sidebar_name": "",
        "sidebar_group": "",
        "cabinet_title": "",
        "cabinet_subtitle": ""
    }

    if user:
        full_name = user[0]
        role = user[1].lower()

        result["sidebar_name"] = full_name

        if role == "student":
            cursor.execute("""
                SELECT g.GroupName
                FROM Students st
                LEFT JOIN Groups g ON st.GroupID = g.GroupID
                WHERE st.UserID = ?
            """, session["user_id"])
            group_row = cursor.fetchone()
            group_name = group_row[0] if group_row else "Группа не указана"

            result["sidebar_group"] = group_name
            result["cabinet_title"] = "Личный кабинет студента"
            result["cabinet_subtitle"] = "Добро пожаловать"

        elif role == "teacher":
            result["sidebar_group"] = "Преподаватель"
            result["cabinet_title"] = "Кабинет преподавателя"
            result["cabinet_subtitle"] = "Добро пожаловать"

    conn.close()
    return result
# ----------------------------
# ГЛАВНАЯ
# ----------------------------
@app.route("/")
def home():
    return render_template("home.html", **get_layout_context())


# ----------------------------
# РЕГИСТРАЦИЯ
# ----------------------------
@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        full_name = request.form["full_name"].strip()
        email = request.form["email"].strip()
        password = request.form["password"]
        role = request.form["role"]

        if not full_name or not email or not password or not role:
            flash("Заполните все поля.")
            return redirect(url_for("register"))

        hashed_password = generate_password_hash(password)
        role_id = get_role_id("student" if role == "student" else "teacher")

        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("SELECT * FROM Users WHERE Email = ?", email)
        existing_user = cursor.fetchone()
        if existing_user:
            conn.close()
            flash("Пользователь с таким email уже существует.")
            return redirect(url_for("register"))

        cursor.execute("""
            INSERT INTO Users (FullName, Email, PasswordHash, RoleID)
            OUTPUT INSERTED.UserID
            VALUES (?, ?, ?, ?)
        """, full_name, email, hashed_password, role_id)

        user_id = cursor.fetchone()[0]

        if role == "student":
            # Привязываем к первой доступной группе, если она есть
            cursor.execute("SELECT TOP 1 GroupID FROM Groups")
            group_row = cursor.fetchone()
            group_id = group_row[0] if group_row else None

            cursor.execute("""
                INSERT INTO Students (UserID, GroupID)
                VALUES (?, ?)
            """, user_id, group_id)

        elif role == "teacher":
            cursor.execute("""
                INSERT INTO Teachers (UserID, Position, Department)
                VALUES (?, ?, ?)
            """, user_id, "Преподаватель", "Не указана")

        conn.commit()
        conn.close()

        flash("Регистрация прошла успешно. Теперь войдите.")
        return redirect(url_for("login"))

    return render_template("register.html", **get_layout_context())


# ----------------------------
# АВТОРИЗАЦИЯ
# ----------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form["email"].strip()
        password = request.form["password"]
        role = request.form["role"]

        conn = get_connection()
        cursor = conn.cursor()

        cursor.execute("""
            SELECT u.UserID, u.FullName, u.Email, u.PasswordHash, r.RoleName
            FROM Users u
            JOIN Roles r ON u.RoleID = r.RoleID
            WHERE u.Email = ?
        """, email)
        user = cursor.fetchone()
        conn.close()

        if not user:
            flash("Пользователь не найден.")
            return redirect(url_for("login"))

        db_role = user[4].lower()
        if db_role != role.lower():
            flash("Выбрана неправильная роль.")
            return redirect(url_for("login"))

        if not check_password_hash(user[3], password):
            flash("Неверный пароль.")
            return redirect(url_for("login"))

        session["user_id"] = user[0]
        session["role"] = db_role
        flash("Вы успешно вошли.")
        return redirect(url_for("dashboard"))

    return render_template("login.html", **get_layout_context())


@app.route("/logout")
def logout():
    session.clear()
    flash("Вы вышли из системы.")
    return redirect(url_for("login"))


# ----------------------------
# DASHBOARD
# ----------------------------
@app.route("/dashboard")
def dashboard():
    user = get_current_user()
    if not user:
        return redirect(url_for("login"))

    conn = get_connection()
    cursor = conn.cursor()

    today_schedule = []

    if user[3].lower() == "student":
        cursor.execute("""
            SELECT TOP 5 s.DayOfWeek, s.StartTime, s.EndTime, sub.SubjectName, u.FullName, s.Room
            FROM Students st
            JOIN Schedule s ON st.GroupID = s.GroupID
            JOIN Subjects sub ON s.SubjectID = sub.SubjectID
            JOIN Teachers t ON s.TeacherID = t.TeacherID
            JOIN Users u ON t.UserID = u.UserID
            WHERE st.UserID = ?
            ORDER BY
                CASE s.DayOfWeek
                    WHEN 'Пн' THEN 1
                    WHEN 'Вт' THEN 2
                    WHEN 'Ср' THEN 3
                    WHEN 'Чт' THEN 4
                    WHEN 'Пт' THEN 5
                    WHEN 'Сб' THEN 6
                    WHEN 'Вс' THEN 7
                    ELSE 8
                END,
                s.StartTime
        """, session["user_id"])
        today_schedule = cursor.fetchall()

    elif user[3].lower() == "teacher":
        cursor.execute("""
            SELECT TOP 5 s.DayOfWeek, s.StartTime, s.EndTime, sub.SubjectName, g.GroupName, s.Room
            FROM Teachers t
            JOIN Schedule s ON t.TeacherID = s.TeacherID
            JOIN Subjects sub ON s.SubjectID = sub.SubjectID
            JOIN Groups g ON s.GroupID = g.GroupID
            WHERE t.UserID = ?
            ORDER BY
                CASE s.DayOfWeek
                    WHEN 'Пн' THEN 1
                    WHEN 'Вт' THEN 2
                    WHEN 'Ср' THEN 3
                    WHEN 'Чт' THEN 4
                    WHEN 'Пт' THEN 5
                    WHEN 'Сб' THEN 6
                    WHEN 'Вс' THEN 7
                    ELSE 8
                END,
                s.StartTime
        """, session["user_id"])
        today_schedule = cursor.fetchall()

    conn.close()

    return render_template(
        "dashboard.html",
        user=user,
        today_schedule=today_schedule,
        **get_layout_context()
    )
# ----------------------------
# ЛИЧНЫЙ КАБИНЕТ СТУДЕНТА
# ----------------------------
@app.route("/student/schedule")
@login_required(role="student")
def student_schedule():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT s.DayOfWeek, s.StartTime, s.EndTime, sub.SubjectName, u.FullName, s.Room
        FROM Students st
        JOIN Schedule s ON st.GroupID = s.GroupID
        JOIN Subjects sub ON s.SubjectID = sub.SubjectID
        JOIN Teachers t ON s.TeacherID = t.TeacherID
        JOIN Users u ON t.UserID = u.UserID
        WHERE st.UserID = ?
        ORDER BY
            CASE s.DayOfWeek
                WHEN 'Пн' THEN 1
                WHEN 'Вт' THEN 2
                WHEN 'Ср' THEN 3
                WHEN 'Чт' THEN 4
                WHEN 'Пт' THEN 5
                WHEN 'Сб' THEN 6
                WHEN 'Вс' THEN 7
                ELSE 8
            END,
            s.StartTime
    """, session["user_id"])

    rows = cursor.fetchall()
    conn.close()

    grouped_schedule = {}
    for row in rows:
        day = row[0]
        if day not in grouped_schedule:
            grouped_schedule[day] = []
        grouped_schedule[day].append(row)

    return render_template("schedule_grouped.html", schedule=grouped_schedule, role="student", **get_layout_context())
@app.route("/student/grades")
@login_required(role="student")
def student_grades():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT sub.SubjectName, g.Module1, g.Module2, g.Exam, g.Total
        FROM Grades g
        JOIN Students st ON g.StudentID = st.StudentID
        JOIN Subjects sub ON g.SubjectID = sub.SubjectID
        WHERE st.UserID = ?
    """, session["user_id"])

    grades = cursor.fetchall()
    conn.close()
    return render_template("grades.html", grades=grades, **get_layout_context())
@app.route("/student/gpa")
@login_required(role="student")
def gpa():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT g.Module1, g.Module2, g.Exam
        FROM Grades g
        JOIN Students st ON g.StudentID = st.StudentID
        WHERE st.UserID = ?
    """, session["user_id"])

    rows = cursor.fetchall()
    conn.close()

    if not rows:
        calculated_gpa = 0
    else:
        total = 0
        count = 0
        for row in rows:
            m1 = row[0] or 0
            m2 = row[1] or 0
            exam = row[2] or 0
            avg = (m1 + m2 + exam) / 3

            if avg >= 95:
                gp = 4.0
            elif avg >= 90:
                gp = 3.7
            elif avg >= 85:
                gp = 3.3
            elif avg >= 80:
                gp = 3.0
            elif avg >= 75:
                gp = 2.7
            elif avg >= 70:
                gp = 2.3
            elif avg >= 65:
                gp = 2.0
            elif avg >= 60:
                gp = 1.7
            else:
                gp = 0.0

            total += gp
            count += 1

        calculated_gpa = round(total / count, 2)

    return render_template("gpa.html", gpa=calculated_gpa, **get_layout_context())


@app.route("/student/materials")
@login_required(role="student")
def student_materials():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT m.MaterialID, m.Title, m.Description, m.FileName, sub.SubjectName, u.FullName, m.UploadDate
        FROM Materials m
        JOIN Subjects sub ON m.SubjectID = sub.SubjectID
        JOIN Teachers t ON m.TeacherID = t.TeacherID
        JOIN Users u ON t.UserID = u.UserID
        ORDER BY m.UploadDate DESC
    """)
    materials = cursor.fetchall()
    conn.close()
    return render_template("materials.html", materials=materials, role="student", **get_layout_context())


@app.route("/student/subjects", methods=["GET", "POST"])
@login_required(role="student")
def register_subjects():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT StudentID FROM Students WHERE UserID = ?", session["user_id"])
    student_row = cursor.fetchone()
    student_id = student_row[0]

    if request.method == "POST":
        subject_id = request.form.get("subject_id")

        cursor.execute("""
            SELECT * FROM Enrollments
            WHERE StudentID = ? AND SubjectID = ?
        """, student_id, subject_id)

        exists = cursor.fetchone()
        if exists:
            flash("Вы уже зарегистрированы на эту дисциплину.")
        else:
            cursor.execute("""
                INSERT INTO Enrollments (StudentID, SubjectID)
                VALUES (?, ?)
            """, student_id, subject_id)
            conn.commit()
            flash("Регистрация на дисциплину выполнена.")

    cursor.execute("SELECT SubjectID, SubjectName FROM Subjects")
    subjects = cursor.fetchall()

    cursor.execute("""
        SELECT e.EnrollmentID, s.SubjectName
        FROM Enrollments e
        JOIN Subjects s ON e.SubjectID = s.SubjectID
        WHERE e.StudentID = ?
    """, student_id)
    my_subjects = cursor.fetchall()

    conn.close()
    return render_template("register_subject.html", subjects=subjects, my_subjects=my_subjects, **get_layout_context())


# ----------------------------
# ЛИЧНЫЙ КАБИНЕТ ПРЕПОДАВАТЕЛЯ
# ----------------------------
@app.route("/teacher/schedule")
@login_required(role="teacher")
def teacher_schedule():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT s.DayOfWeek, s.StartTime, s.EndTime, sub.SubjectName, g.GroupName, s.Room
        FROM Teachers t
        JOIN Schedule s ON t.TeacherID = s.TeacherID
        JOIN Subjects sub ON s.SubjectID = sub.SubjectID
        JOIN Groups g ON s.GroupID = g.GroupID
        WHERE t.UserID = ?
        ORDER BY
            CASE s.DayOfWeek
                WHEN 'Пн' THEN 1
                WHEN 'Вт' THEN 2
                WHEN 'Ср' THEN 3
                WHEN 'Чт' THEN 4
                WHEN 'Пт' THEN 5
                WHEN 'Сб' THEN 6
                WHEN 'Вс' THEN 7
                ELSE 8
            END,
            s.StartTime
    """, session["user_id"])

    rows = cursor.fetchall()
    conn.close()

    grouped_schedule = {}
    for row in rows:
        day = row[0]
        if day not in grouped_schedule:
            grouped_schedule[day] = []
        grouped_schedule[day].append(row)

    return render_template("schedule_grouped.html", schedule=grouped_schedule, role="teacher", **get_layout_context())

@app.route("/teacher/groups")
@login_required(role="teacher")
def teacher_groups():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT DISTINCT g.GroupID, g.GroupName
        FROM Schedule s
        JOIN Teachers t ON s.TeacherID = t.TeacherID
        JOIN Groups g ON s.GroupID = g.GroupID
        WHERE t.UserID = ?
    """, session["user_id"])

    groups = cursor.fetchall()
    conn.close()
    return render_template("groups.html", groups=groups, **get_layout_context())


@app.route("/teacher/group/<int:group_id>/grades", methods=["GET", "POST"])
@login_required(role="teacher")
def grade_group(group_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT TeacherID FROM Teachers WHERE UserID = ?", session["user_id"])
    teacher_id = cursor.fetchone()[0]

    if request.method == "POST":
        student_id = request.form["student_id"]
        subject_id = request.form["subject_id"]

        module1 = int(request.form.get("module1") or 0)
        module2 = int(request.form.get("module2") or 0)
        exam = int(request.form.get("exam") or 0)

        module1 = min(module1, 30)
        module2 = min(module2, 30)
        exam = min(exam, 40)

        total = module1 + module2 + exam

    cursor.execute("""
        SELECT GradeID FROM Grades
        WHERE StudentID = ? AND SubjectID = ?
    """, student_id, subject_id)
    row = cursor.fetchone()

    if row:
        cursor.execute("""
            UPDATE Grades
            SET Module1 = ?, Module2 = ?, Exam = ?, Total = ?
            WHERE GradeID = ?
        """, module1, module2, exam, total, row[0])
    else:
        cursor.execute("""
            INSERT INTO Grades (StudentID, SubjectID, Module1, Module2, Exam, Total)
            VALUES (?, ?, ?, ?, ?, ?)
        """, student_id, subject_id, module1, module2, exam, total)

    conn.commit()
    flash("Оценка сохранена.")

    cursor.execute("""
        SELECT st.StudentID, u.FullName
        FROM Students st
        JOIN Users u ON st.UserID = u.UserID
        WHERE st.GroupID = ?
    """, group_id)
    students = cursor.fetchall()

    cursor.execute("""
        SELECT DISTINCT sub.SubjectID, sub.SubjectName
        FROM Schedule s
        JOIN Subjects sub ON s.SubjectID = sub.SubjectID
        WHERE s.GroupID = ? AND s.TeacherID = ?
    """, group_id, teacher_id)
    subjects = cursor.fetchall()

    conn.close()
    return render_template("grade_group.html", students=students, subjects=subjects, group_id=group_id, **get_layout_context())


@app.route("/teacher/materials", methods=["GET", "POST"])
@login_required(role="teacher")
def teacher_materials():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT TeacherID FROM Teachers WHERE UserID = ?", session["user_id"])
    teacher_id = cursor.fetchone()[0]

    if request.method == "POST":
        title = request.form["title"]
        description = request.form["description"]
        subject_id = request.form["subject_id"]
        file = request.files.get("file")

        filename = None
        if file and file.filename:
            filename = secure_filename(file.filename)
            file.save(os.path.join(app.config["UPLOAD_FOLDER"], filename))

        cursor.execute("""
            INSERT INTO Materials (Title, Description, FileName, SubjectID, TeacherID)
            VALUES (?, ?, ?, ?, ?)
        """, title, description, filename, subject_id, teacher_id)
        conn.commit()
        flash("Материал загружен.")

    cursor.execute("""
        SELECT DISTINCT sub.SubjectID, sub.SubjectName
        FROM Schedule s
        JOIN Subjects sub ON s.SubjectID = sub.SubjectID
        WHERE s.TeacherID = ?
    """, teacher_id)
    subjects = cursor.fetchall()

    cursor.execute("""
        SELECT m.MaterialID, m.Title, m.Description, m.FileName, sub.SubjectName, m.UploadDate
        FROM Materials m
        JOIN Subjects sub ON m.SubjectID = sub.SubjectID
        WHERE m.TeacherID = ?
        ORDER BY m.UploadDate DESC
    """, teacher_id)
    materials = cursor.fetchall()

    conn.close()
    return render_template("materials.html", materials=materials, subjects=subjects, role="teacher", **get_layout_context())


@app.route("/uploads/<filename>")
def uploaded_file(filename):
    return send_from_directory(app.config["UPLOAD_FOLDER"], filename)


@app.route("/teacher/attendance", methods=["GET", "POST"])
@login_required(role="teacher")
def attendance():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT TeacherID FROM Teachers WHERE UserID = ?", session["user_id"])
    teacher_id = cursor.fetchone()[0]

    selected_group = request.args.get("group_id")
    students = []
    subjects = []
    attendance_records = []

    if request.method == "POST":
        selected_group = request.form.get("group_id")
        subject_id = request.form["subject_id"]
        lesson_date = request.form["lesson_date"]

        statuses = request.form.to_dict(flat=False)

        for key, value in statuses.items():
            if key.startswith("student_"):
                student_id = key.split("_")[1]
                status = value[0]

                # Проверяем, есть ли уже запись за эту дату/предмет/студента
                cursor.execute("""
                    SELECT AttendanceID
                    FROM Attendance
                    WHERE StudentID = ? AND SubjectID = ? AND TeacherID = ? AND LessonDate = ?
                """, student_id, subject_id, teacher_id, lesson_date)
                existing = cursor.fetchone()

                if existing:
                    cursor.execute("""
                        UPDATE Attendance
                        SET Status = ?
                        WHERE AttendanceID = ?
                    """, status, existing[0])
                else:
                    cursor.execute("""
                        INSERT INTO Attendance (StudentID, SubjectID, TeacherID, LessonDate, Status)
                        VALUES (?, ?, ?, ?, ?)
                    """, student_id, subject_id, teacher_id, lesson_date, status)

        conn.commit()
        flash("Посещаемость сохранена.")
        return redirect(url_for("attendance", group_id=selected_group))

    # Группы только этого преподавателя
    cursor.execute("""
        SELECT DISTINCT g.GroupID, g.GroupName
        FROM Schedule s
        JOIN Groups g ON s.GroupID = g.GroupID
        WHERE s.TeacherID = ?
        ORDER BY g.GroupName
    """, teacher_id)
    groups = cursor.fetchall()

    if selected_group:
        # Студенты выбранной группы
        cursor.execute("""
            SELECT st.StudentID, u.FullName
            FROM Students st
            JOIN Users u ON st.UserID = u.UserID
            WHERE st.GroupID = ?
            ORDER BY u.FullName
        """, selected_group)
        students = cursor.fetchall()

        # Предметы этого преподавателя в этой группе
        cursor.execute("""
            SELECT DISTINCT sub.SubjectID, sub.SubjectName
            FROM Schedule s
            JOIN Subjects sub ON s.SubjectID = sub.SubjectID
            WHERE s.TeacherID = ? AND s.GroupID = ?
            ORDER BY sub.SubjectName
        """, teacher_id, selected_group)
        subjects = cursor.fetchall()

        # Уже сохраненные записи журнала
        cursor.execute("""
            SELECT 
                a.AttendanceID,
                u.FullName,
                sub.SubjectName,
                a.LessonDate,
                a.Status
            FROM Attendance a
            JOIN Students st ON a.StudentID = st.StudentID
            JOIN Users u ON st.UserID = u.UserID
            JOIN Subjects sub ON a.SubjectID = sub.SubjectID
            WHERE a.TeacherID = ? AND st.GroupID = ?
            ORDER BY a.LessonDate DESC, u.FullName
        """, teacher_id, selected_group)
        attendance_records = cursor.fetchall()

    conn.close()

    return render_template(
        "attendance.html",
        groups=groups,
        students=students,
        subjects=subjects,
        attendance_records=attendance_records,
        selected_group=selected_group,
        **get_layout_context()
    )

@app.route("/teacher/tests")
@login_required(role="teacher")
def teacher_tests():
    return render_template("base.html", content_title="Тестирование", content_text="Раздел тестирования можно добавить следующим этапом.", **get_layout_context())

def get_layout_context():
    if "user_id" not in session:
        return {}

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT u.FullName, r.RoleName
        FROM Users u
        JOIN Roles r ON u.RoleID = r.RoleID
        WHERE u.UserID = ?
    """, session["user_id"])
    user = cursor.fetchone()

    result = {
        "sidebar_name": user[0] if user else "",
        "sidebar_group": "",
        "cabinet_title": "",
        "cabinet_subtitle": ""
    }

    if user:
        full_name = user[0]
        role = user[1].lower()

        if role == "student":
            cursor.execute("""
                SELECT g.GroupName
                FROM Students st
                LEFT JOIN Groups g ON st.GroupID = g.GroupID
                WHERE st.UserID = ?
            """, session["user_id"])
            group_row = cursor.fetchone()
            group_name = group_row[0] if group_row else "Группа не указана"

            result["sidebar_group"] = group_name
            result["cabinet_title"] = full_name
            result["cabinet_subtitle"] = group_name

        elif role == "teacher":
            result["cabinet_title"] = full_name
            result["cabinet_subtitle"] = "Кабинет преподавателя"

    conn.close()
    return result
# ----------------------------
# ЗАПУСК
# ----------------------------
if __name__ == "__main__":
    init_extra_tables()
    app.run(debug=True)