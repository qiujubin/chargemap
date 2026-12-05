# 在导入 app 前设置环境：临时数据目录 + 管理员账号，避免污染真实 data/
import os
import tempfile

_TMP = tempfile.mkdtemp(prefix="cm_test_")
os.environ["CHARGEMAP_DATA_DIR"] = _TMP
os.environ["CHARGEMAP_NO_BACKUP_THREAD"] = "1"
os.environ.setdefault("ADMIN_USERNAME", "admin")
os.environ.setdefault("ADMIN_PASSWORD", "admin123456")
