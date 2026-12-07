CREATE TABLE user (
    id INTEGER NOT NULL,
    username VARCHAR(80) NOT NULL,
    password_hash VARCHAR(255) NOT NULL,
    full_name VARCHAR(160) NOT NULL,
    role VARCHAR(20) NOT NULL,
    is_active BOOLEAN NOT NULL,
    failed_login_attempts INTEGER NOT NULL,
    locked_until DATETIME,
    PRIMARY KEY (id)
);

CREATE UNIQUE INDEX ix_user_username ON user (username);

CREATE TABLE patient (
    id INTEGER NOT NULL,
    full_name VARCHAR(160) NOT NULL,
    birth_date DATE NOT NULL,
    phone VARCHAR(40) NOT NULL,
    address TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (id)
);

CREATE INDEX ix_patient_full_name ON patient (full_name);

CREATE TABLE medicine (
    id INTEGER NOT NULL,
    name VARCHAR(160) NOT NULL,
    description TEXT,
    characteristics TEXT,
    side_effects TEXT,
    image_filename VARCHAR(255),
    notes TEXT,
    PRIMARY KEY (id),
    UNIQUE (name)
);

CREATE TABLE call (
    id INTEGER NOT NULL,
    patient_id INTEGER NOT NULL,
    doctor_id INTEGER NOT NULL,
    "datetime" DATETIME NOT NULL,
    complaints TEXT NOT NULL,
    examination_results TEXT,
    diagnosis TEXT NOT NULL,
    recommendations TEXT,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    FOREIGN KEY (patient_id) REFERENCES patient (id),
    FOREIGN KEY (doctor_id) REFERENCES user (id)
);

CREATE TABLE event_log (
    id INTEGER NOT NULL,
    timestamp DATETIME NOT NULL,
    user_id INTEGER,
    "action" VARCHAR(40) NOT NULL,
    details TEXT,
    PRIMARY KEY (id),
    FOREIGN KEY (user_id) REFERENCES user (id)
);

CREATE TABLE call_medicines (
    call_id INTEGER NOT NULL,
    medicine_id INTEGER NOT NULL,
    PRIMARY KEY (call_id, medicine_id),
    FOREIGN KEY (call_id) REFERENCES call (id),
    FOREIGN KEY (medicine_id) REFERENCES medicine (id)
);
