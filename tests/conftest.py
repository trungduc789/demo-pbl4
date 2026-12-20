"""Cấu hình chung cho pytest: không để test ghi file chính sách Admin vào thư mục config/ của dự án."""
import os
import tempfile

os.environ.setdefault(
    "PBL4_ADMIN_POLICY_FILE",
    os.path.join(tempfile.mkdtemp(prefix="pbl4_test_"), "admin_policies.json"),
)
