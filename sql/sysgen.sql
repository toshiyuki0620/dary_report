-- 1. 障害支援区分マスター
CREATE TABLE m_support_category (
    support_category_id INT PRIMARY KEY,
    category_name VARCHAR(50) NOT NULL,
    short_name VARCHAR(20) NOT NULL
);
-- 2. 障害種別マスター
CREATE TABLE m_disability_type (
    disability_type_id INT PRIMARY KEY,
    type_name VARCHAR(50) NOT NULL,
    certificate_type VARCHAR(50) NOT NULL
);
-- 3. 手帳等級マスター
CREATE TABLE m_certificate_grade (
    grade_id INT PRIMARY KEY,
    disability_type_id INT NOT NULL,
    grade_name VARCHAR(30) NOT NULL,
    sort_order INT NOT NULL,
    CONSTRAINT fk_grade_disability_type FOREIGN KEY (disability_type_id) REFERENCES m_disability_type (disability_type_id),
    CONSTRAINT uq_grade_disability_grade UNIQUE (disability_type_id, grade_id)
);
-- 4. 利用者マスター
CREATE TABLE m_user (
    user_id INT PRIMARY KEY,
    user_name VARCHAR(100) NOT NULL,
    support_category_id INT NOT NULL,
    CONSTRAINT fk_user_support_category FOREIGN KEY (support_category_id) REFERENCES m_support_category (support_category_id)
);
-- 5. 利用者障害情報テーブル（中間テーブル）
CREATE TABLE t_user_disability (
    user_disability_id INT PRIMARY KEY,
    user_id INT NOT NULL,
    disability_type_id INT NOT NULL,
    grade_id INT NOT NULL,
    is_primary BOOLEAN NOT NULL DEFAULT FALSE,
    CONSTRAINT fk_user_disability_user FOREIGN KEY (user_id) REFERENCES m_user (user_id),
    CONSTRAINT fk_user_disability_type FOREIGN KEY (disability_type_id) REFERENCES m_disability_type (disability_type_id),
    CONSTRAINT fk_user_disability_grade FOREIGN KEY (grade_id) REFERENCES m_certificate_grade (grade_id),
    CONSTRAINT fk_user_disability_type_grade FOREIGN KEY (disability_type_id, grade_id) REFERENCES m_certificate_grade (disability_type_id, grade_id),
    CONSTRAINT uq_user_disability_pair UNIQUE (user_id, disability_type_id)
);