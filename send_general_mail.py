import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

def send_general_email(email: str, message_text: str):
    
    # Credentials
    sender_email = 'adroituniversal@gmail.com'
    app_password = 'cslp clhh rtci ecbw'
    
    # ---------------------------------------------------------
    # HTML BODY
    # Note: In f-strings, CSS braces { } must be doubled {{ }} 
    # so Python knows they are text, not variables.
    # ---------------------------------------------------------
    body = f"""

<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="utf-8"> 
    <meta name="viewport" content="width=device-width, initial-scale=1.0"> 
    <title>IntelliSmart Consumer Support</title>
    <style>
        body {{ margin: 0; padding: 0; background-color: #eef2f6; font-family: 'Segoe UI', Arial, Helvetica, sans-serif; -webkit-font-smoothing: antialiased; }}
        table {{ border-collapse: collapse; mso-table-lspace: 0pt; mso-table-rspace: 0pt; }}
        img {{ border: 0; outline: none; text-decoration: none; -ms-interpolation-mode: bicubic; }}
        a {{ text-decoration: none; }}
    </style>
</head>
<body style="background-color: #eef2f6; margin: 0; padding: 0;">

    <table width="100%" bgcolor="#eef2f6" cellpadding="0" cellspacing="0" border="0" style="width: 100%; background-color: #eef2f6;">
        <tr>
            <td align="center" style="padding: 40px 15px;">
                
                <table width="600" bgcolor="#ffffff" cellpadding="0" cellspacing="0" border="0" style="max-width: 600px; width: 100%; background-color: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 4px 15px rgba(0, 75, 135, 0.1);">
                    
                    <tr>
                        <td height="6" style="height: 6px; background: linear-gradient(90deg, #004b87 0%, #00a651 100%); font-size: 0; line-height: 0;">&nbsp;</td>
                    </tr>

                    <tr>
                        <td align="center" style="padding: 30px 30px 25px 30px;">
                            <img src="https://www.intellismartinfra.in/_nuxt/img/new_logo_intellismart.78cdbbb.jpg" alt="IntelliSmart Infrastructure" width="220" style="display: block; max-width: 100%; height: auto;">
                        </td>
                    </tr>

                    <tr>
                        <td bgcolor="#004b87" align="center" style="background-color: #004b87; padding: 15px 30px;">
                            <p style="margin: 0; font-family: 'Segoe UI', Arial, sans-serif; font-size: 14px; font-weight: bold; color: #ffffff; text-transform: uppercase; letter-spacing: 1px;">
                                Official Support Notification
                            </p>
                        </td>
                    </tr>

                    <tr>
                        <td style="padding: 40px 40px 20px 40px;">
                            <h1 style="margin: 0 0 20px 0; font-family: 'Segoe UI', Arial, sans-serif; font-size: 20px; color: #004b87; font-weight: bold;">
                                Dear Consumer,
                            </h1>
                            <p style="margin: 0 0 24px 0; font-family: 'Segoe UI', Arial, sans-serif; font-size: 15px; line-height: 1.6; color: #333333;">
                                {message_text}
                            </p>
                        </td>
                    </tr>

                    <tr>
                        <td style="padding: 0 40px 35px 40px;">
                            <table width="100%" bgcolor="#ffffff" cellpadding="0" cellspacing="0" border="0" style="background-color: #ffffff; border: 1px solid #e1e8ed; border-radius: 8px; box-shadow: 0 4px 12px rgba(0, 0, 0, 0.08); padding: 20px;">
                                <tr>
                                    <td align="center" style="font-family: 'Segoe UI', Arial, sans-serif; line-height: 1.6;">
                                        <span style="color: #6c7a89; font-size: 12px; text-transform: uppercase; font-weight: bold; letter-spacing: 0.5px;">Consumer Reference ID</span><br>
                                        <div style="margin-top: 8px;">
                                            <span style="color: #004b87; font-size: 22px; font-weight: bold; font-family: 'Courier New', monospace; background-color: #f4f7f9; padding: 6px 16px; border-radius: 6px; border: 1px solid #dbe3e9;">1004</span>
                                        </div>
                                    </td>
                                </tr>
                            </table>
                        </td>
                    </tr>

                    <tr>
                        <td align="center" style="padding: 0 40px 25px 40px;">
                            <table border="0" cellspacing="0" cellpadding="0">
                                <tr>
                                    <td align="center" bgcolor="#00a651" style="background-color: #00a651; border-radius: 6px;">
                                        <a href="#" target="_blank" style="font-family: 'Segoe UI', Arial, sans-serif; font-size: 15px; font-weight: bold; color: #ffffff; text-decoration: none; padding: 14px 30px; display: inline-block; border-radius: 6px;">Go to Smart Meter Dashboard</a>
                                    </td>
                                </tr>
                            </table>
                        </td>
                    </tr>

                    <tr>
                        <td align="center" style="padding: 0 40px 35px 40px;">
                            <p style="margin: 0; font-family: 'Segoe UI', Arial, sans-serif; font-size: 14px; color: #5a6c7d;">
                                <a href="https://betavolt.adroitsdvc.in" target="_blank" style="color: #004b87; text-decoration: none; font-weight: bold;">betavolt.adroitsdvc.in</a><br>
                                <span style="font-size: 12px; color: #8da1b5; text-transform: uppercase; letter-spacing: 0.5px;">for Instinct 4.0</span>
                            </p>
                        </td>
                    </tr>

                    <tr>
                        <td bgcolor="#002240" style="background-color: #002240; padding: 30px 40px; text-align: center;">
                            <p style="margin: 0 0 15px 0; font-family: 'Segoe UI', Arial, sans-serif; font-size: 13px; line-height: 1.5; color: #8da1b5;">
                                This is an automated communication from the IntelliSmart Consumer Support desk. Please do not reply directly to this email.
                            </p>
                            <div style="height: 1px; background-color: #003a6c; margin: 15px 0;"></div>
                            <p style="margin: 0; font-family: 'Segoe UI', Arial, sans-serif; font-size: 11px; color: #5a7b9c; text-transform: uppercase; letter-spacing: 0.5px;">
                                &copy; 2026 IntelliSmart Infrastructure Pvt. Ltd.<br>
                                <span style="color: #00a651; font-weight: bold;">Empowering a Smarter Grid</span>
                            </p>
                        </td>
                    </tr>

                </table>
                </td>
        </tr>
    </table>

</body>
</html>

    """
    
    # ---------------------------------------------------------
    # EMAIL CONFIGURATION
    # ---------------------------------------------------------
    
    # We rename this to 'msg' so it doesn't conflict with the 'message_text' string
    msg = MIMEMultipart()
    msg['From'] = sender_email
    msg['To'] = "nawazsayyad4347@gmail.com"
    msg['Subject'] = "Update from IntelliSmart Smart Metering Super App" # General Subject

    msg.attach(MIMEText(body, 'html'))

    try:
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(sender_email, app_password)
        text = msg.as_string()
        server.sendmail(sender_email, email, text)
        server.quit()
        print(f"General email sent successfully!")
        return {'emailserver':f"General email sent!"}
    except Exception as e:
        print(f"An error occurred while sending the email: {e}")

