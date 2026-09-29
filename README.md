# RTR Kirana Shop — Setup Notes

## Kya-kya fix hua hai

1. **Login system add kiya** — ab har page login ke bina open nahi hoga.
   - Default username: `admin`
   - Default password: `admin123`
   - **⚠️ Ye defaults hain — deploy karne se pehle env variables se change karo:**
     ```
     ADMIN_USERNAME=your_username
     ADMIN_PASSWORD=your_strong_password
     ```
2. **CSRF protection** — har form (add product, add customer, create bill, payment,
   stock update, delete product, logout) ab ek hidden `csrf_token` field bhejta hai
   jise server verify karta hai. Bina valid token ke koi bhi POST request reject ho
   jayegi.
3. **`SECRET_KEY`** ab hardcoded nahi hai — agar env variable set nahi hai to random
   generate hota hai (lekin phir restart pe sab logged-out ho jayenge, isliye
   production mein `SECRET_KEY` env var zaroor set karo):
   ```
   SECRET_KEY=some-long-random-string
   ```
4. **`debug=True` hata diya** — ab default `False` hai. Local development ke liye
   chahiye to:
   ```
   FLASK_DEBUG=1
   ```
5. **Bill number race condition fix** — ab bill number bill create hone ke baad
   uske apne unique database ID se banta hai, isliye do bill ek hi second mein
   banane par bhi duplicate bill number nahi banega.
6. **Unit mismatch fix** — `add_product` aur `edit_product` forms mein ab same
   unit values hain (`gm`, `liter`, `dozen` sab jagah same).
7. Chhote fixes: stray ` ``` ` markdown fences hata diye, flash messages ab
   success (green) / error (red) sahi se dikhte hain, bill mein quantity clean
   format mein dikhti hai (`2` instead of `2.0`).
8. Har page pe top-right corner mein ek **🚪 Logout** button add kiya hai.

## Kaise chalayein

```bash
pip install flask werkzeug

# Optional but recommended before real use:
export ADMIN_USERNAME="your_username"
export ADMIN_PASSWORD="your_strong_password"
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"

python3 app.py
```

Browser mein `http://localhost:5000` kholo, login karo, aur normal use karo.

## Note

- Database file (`database.db`) pehli baar app run karne par khud ban jaayega.
- Ye ek single-admin login system hai (multi-user/roles nahi hai) — chhoti dukaan
  ke liye kaafi hai. Agar future mein multiple staff members ko alag-alag login
  chahiye ho to batana, wo bhi add kiya ja sakta hai.
