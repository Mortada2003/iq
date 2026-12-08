# سيرفر VPN وبروكسي خاص

سكربت واحد يحول أي VPS (Ubuntu أو Debian) إلى:

| الخدمة | المنفذ | الاستخدام |
|---|---|---|
| **VLESS + Reality** (Xray) | 443/tcp | بروكسي مشفّر يصعب حجبه لأنه يشبه اتصال HTTPS عادي |
| **SOCKS5** | 1080 | بروكسي للتطبيقات والمتصفح، باسم مستخدم وكلمة سر |
| **HTTP proxy** | 8080 | بروكسي HTTP، باسم مستخدم وكلمة سر |
| **WireGuard VPN** (wg-easy) | 51820/udp | VPN كامل، مع لوحة ويب لإضافة الأجهزة |

## شنو تحتاج
1. سيرفر VPS بنظام Ubuntu 22.04 أو 24.04: رام 1GB تكفي، مثل Hetzner أو Vultr أو DigitalOcean (تقريباً 4 إلى 6 دولار بالشهر). اختار موقع قريب مثل ألمانيا أو هولندا.
2. صلاحية root عن طريق SSH.

## التنصيب
```bash
ssh root@IP_السيرفر
git clone https://github.com/Mortada2003/iq.git
cd iq/vpn-server
sudo bash install.sh
```
بنهاية التنصيب يطلع لك:
- رابط `vless://...` وكود QR، تستورده بتطبيق **v2rayNG** (أندرويد)، أو **Streisand / Hiddify** (آيفون)، أو **v2rayN / Hiddify** (ويندوز).
- معلومات SOCKS5 و HTTP.
- كلمة سر لوحة WireGuard.

حتى تعرض المعلومات مرة ثانية: `bash show-config.sh`

## إضافة جهاز للـ VPN
لوحة WireGuard مقفولة على السيرفر نفسه حتى تكون آمنة. من حاسبتك:
```bash
ssh -L 51821:127.0.0.1:51821 root@IP_السيرفر
```
بعدها افتح http://localhost:51821، اضغط **New** وامسح الـ QR من تطبيق **WireGuard**.
إذا تريد اللوحة مفتوحة على الإنترنت (أقل أماناً): `sudo UI_PUBLIC=yes bash install.sh`

## ملاحظات
- كل كلمات السر والمفاتيح تنحفظ بملف `.env` (ما ينرفع على git). لا تشاركه مع أحد.
- إعادة تشغيل `install.sh` تحافظ على نفس المفاتيح. لو تريد مفاتيح جديدة: احذف `.env` وشغّله مرة ثانية.
- SOCKS5 و HTTP غير مشفّرة. للخصوصية استخدم VLESS أو WireGuard.
- إذا انحجب WireGuard عندك، استخدم VLESS Reality لأنه أصعب بالحجب.
- الإيقاف: `docker compose down`
