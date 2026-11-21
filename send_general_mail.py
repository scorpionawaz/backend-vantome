import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

def send_general_email(email: str, project_name: str, microservice_name: str, updates: str):
    
    # Credentials
    sender_email = 'security.adroit.sdvc@gmail.com'
    app_password = 'bphq gyrf syml mdxh'
    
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
    <title>Vantome System Update</title>
    <style>
        /* Web font import for Google Sans/Product Sans with Roboto fallback */
        @import url('https://fonts.googleapis.com/css2?family=Product+Sans:wght@400;700&family=Roboto:wght@400;700&display=swap');
        
        body {{ 
            margin: 0; 
            padding: 0; 
            background-color: #000000; 
            font-family: 'Google Sans', 'Product Sans', Roboto, Arial, sans-serif; 
            -webkit-font-smoothing: antialiased; 
        }}
        table {{ border-collapse: collapse; mso-table-lspace: 0pt; mso-table-rspace: 0pt; }}
    </style>
</head>
<body style="background-color: #000000; margin: 0; padding: 0;">

    <table width="100%" bgcolor="#000000" cellpadding="0" cellspacing="0" border="0" style="width: 100%; background-color: #000000;">
        <tr>
            <td align="center" style="padding: 40px 15px;">
                
                <table width="600" bgcolor="#0d0d0d" cellpadding="0" cellspacing="0" border="0" style="max-width: 600px; width: 100%; background-color: #0d0d0d; border-radius: 8px; border: 1px solid #333333; overflow: hidden; box-shadow: 0 4px 20px rgba(255, 255, 255, 0.05);">
                    
                    <tr>
                        <td height="4" style="height: 4px; background: linear-gradient(90deg, #4da6ff 0%, #b366ff 100%); font-size: 0; line-height: 0;">&nbsp;</td>
                    </tr>

                    <tr>
                        <td align="center" style="padding: 30px 30px 20px 30px; border-bottom: 1px solid #222222;">
                            <h1 style="margin: 0; font-family: 'Google Sans', Roboto, Arial, sans-serif; font-size: 24px; font-weight: bold; letter-spacing: 1px; color: #ffffff;">
                                VANTOME
                            </h1>
                            <p style="margin: 5px 0 0 0; font-family: 'Google Sans', Roboto, Arial, sans-serif; font-size: 12px; color: #ffffff; text-transform: uppercase; letter-spacing: 2px;">
                                Self-Healing Microservices Agent
                            </p>
                        </td>
                    </tr>

                    <tr>
                        <td style="padding: 40px;">
                            
                            <div style="font-family: 'Google Sans', Roboto, Arial, sans-serif; color: #ffffff; font-size: 13px; text-transform: uppercase; letter-spacing: 1px; margin-bottom: 4px;">Project Name</div>
                            <div style="font-family: 'Google Sans', Roboto, Arial, sans-serif; font-size: 16px; font-weight: bold; margin-bottom: 24px; color: #ffffff;">{project_name}</div>
                            
                            <div style="font-family: 'Google Sans', Roboto, Arial, sans-serif; color: #ffffff; font-size: 13px; text-transform: uppercase; letter-spacing: 1px; margin-bottom: 4px;">Microservice Name</div>
                            <div style="font-family: 'Google Sans', Roboto, Arial, sans-serif; font-size: 16px; font-weight: bold; margin-bottom: 24px; color: #ffffff;">{microservice_name}</div>
                            
                            <div style="font-family: 'Google Sans', Roboto, Arial, sans-serif; color: #ffffff; font-size: 13px; text-transform: uppercase; letter-spacing: 1px; margin-bottom: 8px;">Updates / Actions Taken</div>
                            <div style="background-color: #1a1a1a; border-left: 4px solid #4da6ff; padding: 15px; border-radius: 0 4px 4px 0;">
                                <p style="margin: 0; font-family: 'Google Sans', Roboto, Arial, sans-serif; font-size: 14px; line-height: 1.6; color: #ffffff;">
                                    {updates}
                                </p>
                            </div>

                        </td>
                    </tr>

                    <tr>
                        <td bgcolor="#050505" style="background-color: #050505; padding: 25px 40px; text-align: center; border-top: 1px solid #222222;">
                            <p style="margin: 0 0 10px 0; font-family: 'Google Sans', Roboto, Arial, sans-serif; font-size: 14px; font-weight: bold; color: #ffffff;">
                                Done by Vantome Self-Healing Microservices Agent
                            </p>
                            <p style="margin: 0; font-family: 'Google Sans', Roboto, Arial, sans-serif; font-size: 11px; color: #ffffff; text-transform: uppercase; letter-spacing: 0.5px;">
                                This is an automated system resolution notification.<br>
                                &copy; 2026 Vantome Systems.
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
    
    msg = MIMEMultipart()
    msg['From'] = sender_email
    msg['To'] = email
    msg['Subject'] = f"Vantome Agent Action: {microservice_name} Updated"

    msg.attach(MIMEText(body, 'html'))

    try:
        server = smtplib.SMTP('smtp.gmail.com', 587)
        server.starttls()
        server.login(sender_email, app_password)
        text = msg.as_string()
        server.sendmail(sender_email, email, text)
        server.quit()
        print("Vantome email sent successfully!")
        return {'emailserver': "Vantome email sent successfully!"}
    except Exception as e:
        print(f"An error occurred while sending the email: {e}")
        return {'emailserver': f"Error: {e}"}