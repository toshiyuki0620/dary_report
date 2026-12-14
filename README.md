# dary_report

## Neonデータベースの設定

Neonの接続情報は `.env` に設定します。`.env.example` を `.env` にコピーし、
Neonの接続情報に置き換えてください。`.env` はGit管理対象外です。

```sh
cp -n .env.example .env
```

依存パッケージをインストールしてからアプリを起動してください。

```sh
pip install -r requirements.txt
```