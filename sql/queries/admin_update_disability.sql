UPDATE t_user_disability
SET disability_type_id = %s,
    grade_id = %s,
    is_primary = %s
WHERE user_disability_id = %s
    AND user_id = %s
