-- Chế độ ghim theo từng lần chạy. Mọi lần chạy trước bản 1.1.0 đều là quy trình Có phí.
ALTER TABLE runs ADD COLUMN mode TEXT NOT NULL DEFAULT 'paid' CHECK (mode IN ('free','paid'));
