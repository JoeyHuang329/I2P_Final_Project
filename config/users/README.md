# config/users/

每位使用者／受試者一份 `<uid>.yaml`，存放個人化校準結果與器材。

- **這個資料夾的內容不進 Git**（`.gitignore` 已排除），因為校準值屬於受試者資料。
- 只有 `example.yaml` 與本說明會進版控。
- 用法：`uv run python -m coach --user s03`
