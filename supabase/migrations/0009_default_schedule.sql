-- Mặc định mới: 2 bài/ngày vào khung trưa và tối (giờ Việt Nam).
alter table settings alter column posts_per_day set default 2;
alter table settings alter column time_windows set default '["12:00","20:30"]'::jsonb;
