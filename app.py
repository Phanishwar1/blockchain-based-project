from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify
import sqlite3
from datetime import datetime, timedelta
import hashlib
import json
import threading

app = Flask(__name__)
app.secret_key = 'blood_chain_secret_key_2024_secure'

# Import the SQLite config
from config import db_config, hash_password, email_config

# =================================================================================
# --- BLOCKCHAIN IMPLEMENTATION ---
# =================================================================================
class Block:
    def __init__(self, index, timestamp, data, previous_hash):
        self.index = index
        self.timestamp = timestamp
        self.data = data
        self.previous_hash = previous_hash
        self.hash = self.calculate_hash()

    def calculate_hash(self):
        block_string = json.dumps({
            "index": self.index,
            "timestamp": self.timestamp,
            "data": self.data,
            "previous_hash": self.previous_hash
        }, sort_keys=True).encode()
        return hashlib.sha256(block_string).hexdigest()

    def to_dict(self):
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "data": self.data,
            "previous_hash": self.previous_hash,
            "hash": self.hash
        }

class Blockchain:
    def __init__(self):
        self.chain = [self.create_genesis_block()]
        
    def create_genesis_block(self):
        return Block(0, str(datetime.now()), {"message": "Genesis Block", "type": "genesis"}, "0")
    
    def get_latest_block(self):
        return self.chain[-1]
    
    def add_block(self, data):
        latest_block = self.get_latest_block()
        new_block = Block(
            index=len(self.chain),
            timestamp=str(datetime.now()),
            data=data,
            previous_hash=latest_block.hash
        )
        self.chain.append(new_block)
        return new_block.hash
    
    def is_chain_valid(self):
        for i in range(1, len(self.chain)):
            current_block = self.chain[i]
            previous_block = self.chain[i-1]
            
            if current_block.hash != current_block.calculate_hash():
                return False
            
            if current_block.previous_hash != previous_block.hash:
                return False
        return True
    
    def get_all_blocks(self):
        return [block.to_dict() for block in self.chain]

    def get_chain_length(self):
        return len(self.chain)

# Initialize blockchain
blood_donation_blockchain = Blockchain()

# =================================================================================
# --- HELPER FUNCTIONS ---
# =================================================================================
def get_db_connection():
    return db_config.get_connection()

def get_today_date():
    return datetime.now().strftime('%Y-%m-%d')

def log_system_activity(level, user_type, message, user_id=None, source='web'):
    """
    Log system-level activities (e.g., admin actions) in the database.
    Assumes a 'system_activity_log' table exists.
    """
    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO system_activity_log (level, user_type, user_id, message, source, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (level, user_type, user_id, message, source, str(datetime.now())))
            conn.commit()
        except Exception as e:
            # Print a warning if logging itself fails, but don't halt the main process
            print(f"⚠️ Warning: Failed to log system activity: {e}")
        finally:
            conn.close()


# Email Alert Functions
def send_bulk_emails(recipients, subject, message):
    """Send emails to multiple recipients in background"""
    def send_emails():
        success_count = 0
        failed_count = 0
        
        for recipient in recipients:
            if email_config.send_email(recipient['email'], subject, message):
                success_count += 1
                # Log successful email
                log_email_alert('admin', 1, 'donor', recipient['email'], subject, message, recipient.get('blood_group'))
            else:
                failed_count += 1
                # Log failed email
                log_email_alert('admin', 1, 'donor', recipient['email'], subject, message, recipient.get('blood_group'), 'Failed')
        
        print(f"📧 Email campaign completed: {success_count} sent, {failed_count} failed")
    
    # Run in background thread
    thread = threading.Thread(target=send_emails)
    thread.daemon = True
    thread.start()
    
    return len(recipients)

def log_email_alert(sender_type, sender_id, recipient_type, recipient_email, subject, message, blood_group=None, status='Sent'):
    """Log email alert in database"""
    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO email_alerts (sender_type, sender_id, recipient_type, recipient_email, subject, message, blood_group, status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (sender_type, sender_id, recipient_type, recipient_email, subject, message, blood_group, status))
            conn.commit()
        except Exception as e:
            print(f"❌ Failed to log email alert: {e}")
        finally:
            conn.close()

def send_blood_request_alert(hospital_id, patient_name, blood_group, quantity, urgency):
    """Send blood request alerts to matching blood banks and donors"""
    conn = get_db_connection()
    if not conn:
        return False
    
    try:
        cursor = conn.cursor()
        
        # Get hospital info
        cursor.execute("SELECT name FROM hospital WHERE id = ?", (hospital_id,))
        hospital = cursor.fetchone()
        hospital_name = hospital[0] if hospital else "Unknown Hospital"
        
        # Prepare email content
        subject = f"🚨 URGENT: Blood Required - {blood_group}"
        message = f"""
        <html>
        <body>
            <h2 style="color: #dc3545;">🚨 URGENT BLOOD REQUEST</h2>
            <p><strong>Hospital:</strong> {hospital_name}</p>
            <p><strong>Patient:</strong> {patient_name}</p>
            <p><strong>Blood Group Required:</strong> <span style="color: #dc3545; font-weight: bold;">{blood_group}</span></p>
            <p><strong>Quantity Needed:</strong> {quantity} ml</p>
            <p><strong>Urgency Level:</strong> {urgency}</p>
            <p><strong>Request Time:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
            <hr>
            <p style="color: #6c757d;">This is an automated alert from BloodChain System.</p>
            <p style="color: #6c757d;">Please respond immediately if you can help.</p>
        </body>
        </html>
        """
        
        # Send to blood banks
        cursor.execute("SELECT email, name FROM blood_banker")
        blood_banks = cursor.fetchall()
        
        for bank in blood_banks:
            bank_email, bank_name = bank
            bank_message = message + f"\n<p><strong>Contact Hospital Directly:</strong> {hospital_name}</p>"
            if email_config.send_email(bank_email, subject, bank_message):
                log_email_alert('hospital', hospital_id, 'blood_bank', bank_email, subject, bank_message, blood_group)
        
        # Send to donors with matching blood group
        cursor.execute("SELECT email, name FROM donor WHERE blood_group = ? AND is_available = 1", (blood_group,))
        matching_donors = cursor.fetchall()
        
        for donor in matching_donors:
            donor_email, donor_name = donor
            donor_message = message + f"""
            <p><strong>Dear {donor_name},</strong></p>
            <p>Your blood group matches the urgent requirement. If you're available and eligible to donate, please contact the hospital immediately or visit your nearest blood bank.</p>
            <p style="color: #dc3545; font-weight: bold;">Your donation can save a life!</p>
            """
            if email_config.send_email(donor_email, subject, donor_message):
                log_email_alert('hospital', hospital_id, 'donor', donor_email, subject, donor_message, blood_group)
        
        return True
        
    except Exception as e:
        print(f"❌ Failed to send blood request alerts: {e}")
        return False
    finally:
        conn.close()

# =================================================================================
# --- CORE ROUTES ---
# =================================================================================
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully!', 'success')
    return redirect(url_for('index'))

# =================================================================================
# --- ADMIN ROUTES ---
# =================================================================================

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        # Default admin credentials
        if username == 'admin' and password == 'admin123':
            session['admin_id'] = 1
            session['admin_username'] = 'admin'
            flash('Admin login successful!', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid admin credentials!', 'error')
    
    return render_template('admin_login.html')

@app.route('/admin/dashboard')
def admin_dashboard():
    if 'admin_id' not in session:
        flash('Please login as admin first!', 'error')
        return redirect(url_for('admin_login'))
    
    conn = get_db_connection()
    stats = {}
    if conn:
        try:
            cursor = conn.cursor()
            
            # Get statistics
            cursor.execute("SELECT COUNT(*) as count FROM donor")
            stats['total_donors'] = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) as count FROM blood_banker")
            stats['total_blood_bankers'] = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) as count FROM hospital")
            stats['total_hospitals'] = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) as count FROM patient")
            stats['total_patients'] = cursor.fetchone()[0]
            
            cursor.execute("SELECT blood_group, SUM(quantity_ml) as total FROM blood_inventory WHERE status = 'Available' GROUP BY blood_group")
            blood_data = cursor.fetchall()
            stats['blood_inventory'] = [{'blood_group': row[0], 'total': row[1] or 0} for row in blood_data]
            
        except Exception as e:
            print(f"Error fetching stats: {e}")
            stats = {
                'total_donors': 0,
                'total_blood_bankers': 0,
                'total_hospitals': 0,
                'total_patients': 0,
                'blood_inventory': []
            }
        finally:
            conn.close()
    
    return render_template('admin_dashboard.html', stats=stats, email_config=email_config)

@app.route('/admin/send_alerts', methods=['GET', 'POST'])
def admin_send_alerts():
    if 'admin_id' not in session:
        flash('Please login as admin first!', 'error')
        return redirect(url_for('admin_login'))
    
    if request.method == 'POST':
        alert_type = request.form['alert_type']
        blood_group = request.form.get('blood_group', '')
        subject = request.form['subject']
        message = request.form['message']
        
        conn = get_db_connection()
        if not conn:
            flash('Database connection failed!', 'error')
            return render_template('admin_send_alerts.html')
        
        try:
            cursor = conn.cursor()
            
            # Get recipients based on alert type
            if alert_type == 'all_donors':
                cursor.execute("SELECT email, name, blood_group FROM donor WHERE is_available = 1")
                recipients = [{'email': row[0], 'name': row[1], 'blood_group': row[2]} for row in cursor.fetchall()]
                filter_desc = "all available donors"
            elif alert_type == 'specific_blood_group':
                cursor.execute("SELECT email, name, blood_group FROM donor WHERE blood_group = ? AND is_available = 1", (blood_group,))
                recipients = [{'email': row[0], 'name': row[1], 'blood_group': row[2]} for row in cursor.fetchall()]
                filter_desc = f"donors with blood group {blood_group}"
            elif alert_type == 'blood_banks':
                cursor.execute("SELECT email, name FROM blood_banker")
                recipients = [{'email': row[0], 'name': row[1]} for row in cursor.fetchall()]
                filter_desc = "all blood banks"
            elif alert_type == 'hospitals':
                cursor.execute("SELECT email, name FROM hospital")
                recipients = [{'email': row[0], 'name': row[1]} for row in cursor.fetchall()]
                filter_desc = "all hospitals"
            else:
                flash('Invalid alert type!', 'error')
                return render_template('admin_send_alerts.html')
            
            if not recipients:
                flash('No recipients found for the selected criteria!', 'warning')
                return render_template('admin_send_alerts.html')
            
            # Send emails in background
            total_recipients = send_bulk_emails(recipients, subject, message)
            
            flash(f'✅ Alert sent to {total_recipients} {filter_desc}! Emails are being processed in background.', 'success')
            return redirect(url_for('admin_dashboard'))
            
        except Exception as e:
            flash(f'Failed to send alerts: {str(e)}', 'error')
        finally:
            conn.close()
    
    return render_template('admin_send_alerts.html')

@app.route('/admin/email_logs')
def admin_email_logs():
    if 'admin_id' not in session:
        flash('Please login as admin first!', 'error')
        return redirect(url_for('admin_login'))
    
    conn = get_db_connection()
    email_logs = []
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT ea.*, 
                       CASE 
                           WHEN ea.sender_type = 'admin' THEN 'System Admin'
                           WHEN ea.sender_type = 'hospital' THEN h.name
                           ELSE ea.sender_type 
                       END as sender_name,
                       CASE 
                           WHEN ea.recipient_type = 'donor' THEN d.name
                           WHEN ea.recipient_type = 'blood_bank' THEN bb.name
                           ELSE ea.recipient_type 
                       END as recipient_name
                FROM email_alerts ea
                LEFT JOIN hospital h ON ea.sender_id = h.id AND ea.sender_type = 'hospital'
                LEFT JOIN donor d ON ea.recipient_email = d.email AND ea.recipient_type = 'donor'
                LEFT JOIN blood_banker bb ON ea.recipient_email = bb.email AND ea.recipient_type = 'blood_bank'
                ORDER BY ea.created_at DESC
                LIMIT 100
            """)
            logs = cursor.fetchall()
            for log in logs:
                email_logs.append({
                    'id': log[0],
                    'sender_type': log[1],
                    'sender_name': log[9], # Adjust index based on your DB schema and query result if needed
                    'recipient_type': log[3],
                    'recipient_email': log[4],
                    'recipient_name': log[10], # Adjust index based on your DB schema and query result if needed
                    'subject': log[5],
                    'blood_group': log[7],
                    'status': log[8],
                    'created_at': log[9] # This index might be wrong, based on the previous lines' index adjustments
                })
        except Exception as e:
            print(f"Error fetching email logs: {e}")
        finally:
            conn.close()
    
    return render_template('admin_email_logs.html', email_logs=email_logs)

# =================================================================================
# --- NEW ADMIN MANAGEMENT ROUTES (Hospital, Blood Banker, Patient, Requests) ---
# =================================================================================

# Admin - View and Manage Hospitals
@app.route('/admin/hospitals')
def admin_hospitals():
    if 'admin_id' not in session:
        flash('Please login as admin first!', 'error')
        return redirect(url_for('admin_login'))
    
    conn = get_db_connection()
    hospitals = []
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT h.*, COUNT(p.id) as patient_count 
                FROM hospital h 
                LEFT JOIN patient p ON h.id = p.hospital_id 
                GROUP BY h.id 
                ORDER BY h.created_at DESC
            """)
            hospital_rows = cursor.fetchall()
            for row in hospital_rows:
                hospitals.append({
                    'id': row[0],
                    'name': row[1],
                    'email': row[2],
                    'license_number': row[4],
                    'phone': row[5],
                    'address': row[6],
                    'specialties': row[7],
                    'created_at': row[8],
                    'patient_count': row[9]
                })
        except Exception as e:
            print(f"Error fetching hospitals: {e}")
        finally:
            conn.close()
    
    return render_template('admin_hospitals.html', hospitals=hospitals)

@app.route('/admin/delete_hospital/<int:hospital_id>', methods=['POST'])
def admin_delete_hospital(hospital_id):
    if 'admin_id' not in session:
        return jsonify({'success': False, 'message': 'Unauthorized'})
    
    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            
            # Check if hospital has patients (guardrail against foreign key issues)
            cursor.execute("SELECT COUNT(*) FROM patient WHERE hospital_id = ?", (hospital_id,))
            patient_count = cursor.fetchone()[0]
            
            if patient_count > 0:
                return jsonify({
                    'success': False, 
                    'message': f'Cannot delete hospital with {patient_count} patient(s). Please reassign or delete patients first.'
                })
            
            # Delete hospital
            cursor.execute("DELETE FROM hospital WHERE id = ?", (hospital_id,))
            conn.commit()
            
            # Log the action using your helper function
            log_system_activity(
                'info', 
                'admin', 
                f'Hospital ID {hospital_id} deleted by admin', 
                session['admin_id'], 
                'admin'
            )
            
            return jsonify({'success': True, 'message': 'Hospital deleted successfully'})
            
        except Exception as e:
            print(f"Error deleting hospital: {e}")
            return jsonify({'success': False, 'message': f'Error: {str(e)}'})
        finally:
            conn.close()
    
    return jsonify({'success': False, 'message': 'Database connection failed'})

# Admin - View and Manage Blood Bankers
@app.route('/admin/blood_bankers')
def admin_blood_bankers():
    if 'admin_id' not in session:
        flash('Please login as admin first!', 'error')
        return redirect(url_for('admin_login'))
    
    conn = get_db_connection()
    blood_bankers = []
    if conn:
        try:
            cursor = conn.cursor()
            # Assuming 'blood_banker_id' exists on 'blood_inventory' for counting their managed stock.
            cursor.execute("""
                SELECT bb.*, 
                       COUNT(bi.id) as inventory_count,
                       SUM(CASE WHEN bi.status = 'Available' THEN bi.quantity_ml ELSE 0 END) as total_blood_ml
                FROM blood_banker bb 
                LEFT JOIN blood_inventory bi ON bb.id = bi.blood_banker_id 
                GROUP BY bb.id 
                ORDER BY bb.created_at DESC
            """)
            banker_rows = cursor.fetchall()
            for row in banker_rows:
                blood_bankers.append({
                    'id': row[0],
                    'name': row[1],
                    'email': row[2],
                    'bank_name': row[4],
                    'license_number': row[5],
                    'phone': row[6],
                    'address': row[7],
                    'created_at': row[8],
                    'inventory_count': row[9],
                    'total_blood_ml': row[10] or 0
                })
        except Exception as e:
            print(f"Error fetching blood bankers: {e}")
        finally:
            conn.close()
    
    return render_template('admin_blood_bankers.html', blood_bankers=blood_bankers)

@app.route('/admin/delete_blood_banker/<int:banker_id>', methods=['POST'])
def admin_delete_blood_banker(banker_id):
    if 'admin_id' not in session:
        return jsonify({'success': False, 'message': 'Unauthorized'})
    
    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            
            # Check if banker has associated blood inventory
            cursor.execute("SELECT COUNT(*) FROM blood_inventory WHERE blood_banker_id = ?", (banker_id,))
            inventory_count = cursor.fetchone()[0]
            
            if inventory_count > 0:
                return jsonify({
                    'success': False, 
                    'message': f'Cannot delete blood banker with {inventory_count} blood inventory record(s). Please reassign inventory first.'
                })
            
            # Delete blood banker
            cursor.execute("DELETE FROM blood_banker WHERE id = ?", (banker_id,))
            conn.commit()
            
            # Log the action
            log_system_activity(
                'info', 
                'admin', 
                f'Blood Banker ID {banker_id} deleted by admin', 
                session['admin_id'], 
                'admin'
            )
            
            return jsonify({'success': True, 'message': 'Blood banker deleted successfully'})
            
        except Exception as e:
            print(f"Error deleting blood banker: {e}")
            return jsonify({'success': False, 'message': f'Error: {str(e)}'})
        finally:
            conn.close()
    
    return jsonify({'success': False, 'message': 'Database connection failed'})

# Admin - View and Manage Patients
@app.route('/admin/patients')
def admin_patients():
    if 'admin_id' not in session:
        flash('Please login as admin first!', 'error')
        return redirect(url_for('admin_login'))
    
    conn = get_db_connection()
    patients = []
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT p.*, h.name as hospital_name 
                FROM patient p 
                LEFT JOIN hospital h ON p.hospital_id = h.id 
                ORDER BY p.requested_date DESC
            """)
            patient_rows = cursor.fetchall()
            for row in patient_rows:
                patients.append({
                    'id': row[0],
                    'name': row[1],
                    'hospital_id': row[2],
                    'hospital_name': row[10] if row[10] else 'Unknown Hospital',
                    'blood_group': row[3],
                    'age': row[4],
                    'gender': row[5],
                    'required_quantity_ml': row[6],
                    'urgency_level': row[7],
                    'status': row[8],
                    'requested_date': row[9]
                })
        except Exception as e:
            print(f"Error fetching patients: {e}")
        finally:
            conn.close()
    
    return render_template('admin_patients.html', patients=patients)

@app.route('/admin/delete_patient/<int:patient_id>', methods=['POST'])
def admin_delete_patient(patient_id):
    if 'admin_id' not in session:
        return jsonify({'success': False, 'message': 'Unauthorized'})
    
    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            
            # Delete patient
            cursor.execute("DELETE FROM patient WHERE id = ?", (patient_id,))
            conn.commit()
            
            # Log the action
            log_system_activity(
                'info', 
                'admin', 
                f'Patient ID {patient_id} deleted by admin', 
                session['admin_id'], 
                'admin'
            )
            
            return jsonify({'success': True, 'message': 'Patient deleted successfully'})
            
        except Exception as e:
            print(f"Error deleting patient: {e}")
            return jsonify({'success': False, 'message': f'Error: {str(e)}'})
        finally:
            conn.close()
    
    return jsonify({'success': False, 'message': 'Database connection failed'})

# Update patient status
@app.route('/admin/update_patient_status/<int:patient_id>', methods=['POST'])
def admin_update_patient_status(patient_id):
    if 'admin_id' not in session:
        return jsonify({'success': False, 'message': 'Unauthorized'})
    
    status = request.form.get('status')
    if status not in ['Pending', 'Approved', 'Rejected', 'Completed', 'Canceled']:
        return jsonify({'success': False, 'message': 'Invalid status'})
    
    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("UPDATE patient SET status = ? WHERE id = ?", (status, patient_id))
            conn.commit()
            
            # Log the action
            log_system_activity(
                'info', 
                'admin', 
                f'Patient ID {patient_id} status updated to {status} by admin', 
                session['admin_id'], 
                'admin'
            )
            
            return jsonify({'success': True, 'message': f'Patient status updated to {status}'})
            
        except Exception as e:
            print(f"Error updating patient status: {e}")
            return jsonify({'success': False, 'message': f'Error: {str(e)}'})
        finally:
            conn.close()
    
    return jsonify({'success': False, 'message': 'Database connection failed'})


# Admin - View Blood Requests
@app.route('/admin/blood_requests')
def admin_blood_requests():
    if 'admin_id' not in session:
        flash('Please login as admin first!', 'error')
        return redirect(url_for('admin_login'))
    
    conn = get_db_connection()
    blood_requests = []
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT br.*, h.email as hospital_email, h.phone as hospital_phone
                FROM blood_requests br
                LEFT JOIN hospital h ON br.hospital_id = h.id
                ORDER BY 
                    CASE br.urgency_level 
                        WHEN 'Critical' THEN 1
                        WHEN 'High' THEN 2
                        WHEN 'Medium' THEN 3
                        WHEN 'Low' THEN 4
                    END,
                    br.created_at DESC
            """)
            request_rows = cursor.fetchall()
            for row in request_rows:
                blood_requests.append({
                    'id': row[0],
                    'hospital_id': row[1],
                    'hospital_name': row[2],
                    'hospital_email': row[12],
                    'hospital_phone': row[13],
                    'blood_group': row[3],
                    'quantity_ml': row[4],
                    'urgency_level': row[5],
                    'purpose': row[6],
                    'status': row[7],
                    'message': row[8],
                    'admin_notes': row[9],
                    'created_at': row[10],
                    'updated_at': row[11]
                })
        except Exception as e:
            print(f"Error fetching blood requests: {e}")
        finally:
            conn.close()
    
    return render_template('admin_blood_requests.html', blood_requests=blood_requests)

# Admin - Update Blood Request Status
@app.route('/admin/update_blood_request_status/<int:request_id>', methods=['POST'])
def admin_update_blood_request_status(request_id):
    if 'admin_id' not in session:
        return jsonify({'success': False, 'message': 'Unauthorized'})
    
    status = request.form.get('status')
    admin_notes = request.form.get('admin_notes', '')
    
    if status not in ['Pending', 'Approved', 'Rejected', 'Completed']:
        return jsonify({'success': False, 'message': 'Invalid status'})
    
    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            
            # Get request details for email notification
            cursor.execute("SELECT * FROM blood_requests WHERE id = ?", (request_id,))
            request_data = cursor.fetchone()
            
            if not request_data:
                return jsonify({'success': False, 'message': 'Request not found'})
            
            # Update request status
            cursor.execute("""
                UPDATE blood_requests 
                SET status = ?, admin_notes = ?, updated_at = CURRENT_TIMESTAMP 
                WHERE id = ?
            """, (status, admin_notes, request_id))
            
            # Send notification email to hospital
            hospital_subject = f"📋 Blood Request Update: {status}"
            hospital_message = f"""
            <html>
            <body>
                <h2 style="color: {'#28a745' if status == 'Approved' else '#dc3545' if status == 'Rejected' else '#17a2b8' if status == 'Completed' else '#6c757d'}">
                    BLOOD REQUEST {status.upper()}
                </h2>
                <div style="background: #f8f9fa; padding: 15px; border-radius: 5px;">
                    <p><strong>Request ID:</strong> #{request_id}</p>
                    <p><strong>Blood Group:</strong> {request_data[3]}</p>
                    <p><strong>Quantity:</strong> {request_data[4]} ml</p>
                    <p><strong>New Status:</strong> 
                        <span style="color: {'#28a745' if status == 'Approved' else '#dc3545' if status == 'Rejected' else '#17a2b8' if status == 'Completed' else '#6c757d'}; font-weight: bold;">
                            {status}
                        </span>
                    </p>
                    <p><strong>Admin Notes:</strong> {admin_notes or 'No additional notes'}</p>
                    <p><strong>Updated At:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                </div>
                <hr>
                <p style="color: #6c757d;">
                    Please check your hospital dashboard for more details.
                </p>
            </body>
            </html>
            """
            
            # Fetch hospital email
            cursor.execute("SELECT email FROM hospital WHERE id = ?", (request_data[1],))
            hospital_email = cursor.fetchone()
            if hospital_email:
                email_config.send_email(hospital_email[0], hospital_subject, hospital_message)
                log_email_alert('admin', session['admin_id'], 'hospital', hospital_email[0], hospital_subject, hospital_message, request_data[3])
            
            conn.commit()
            
            # Log the action
            log_system_activity(
                'info', 
                'admin', 
                f'Blood request {request_id} status updated to {status}', 
                session['admin_id'], 
                'admin'
            )
            
            return jsonify({'success': True, 'message': f'Request status updated to {status}'})
            
        except Exception as e:
            print(f"Error updating blood request status: {e}")
            return jsonify({'success': False, 'message': f'Error: {str(e)}'})
        finally:
            conn.close()
    
    return jsonify({'success': False, 'message': 'Database connection failed'})

# Admin - Delete Blood Request
@app.route('/admin/delete_blood_request/<int:request_id>', methods=['POST'])
def admin_delete_blood_request(request_id):
    if 'admin_id' not in session:
        return jsonify({'success': False, 'message': 'Unauthorized'})
    
    conn = get_db_connection()
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM blood_requests WHERE id = ?", (request_id,))
            conn.commit()
            
            # Log the action
            log_system_activity(
                'info', 
                'admin', 
                f'Blood request {request_id} deleted by admin', 
                session['admin_id'], 
                'admin'
            )
            
            return jsonify({'success': True, 'message': 'Blood request deleted successfully'})
            
        except Exception as e:
            print(f"Error deleting blood request: {e}")
            return jsonify({'success': False, 'message': f'Error: {str(e)}'})
        finally:
            conn.close()
    
    return jsonify({'success': False, 'message': 'Database connection failed'})


# =================================================================================
# --- BLOOD BANKER ROUTES ---
# =================================================================================
@app.route('/blood_banker/register', methods=['GET', 'POST'])
def blood_banker_registration():
    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']
        bank_name = request.form['bank_name']
        license_number = request.form['license_number']
        phone = request.form['phone']
        address = request.form['address']
        
        print(f"🔸 Attempting to register blood bank: {bank_name}, {email}")
        
        conn = get_db_connection()
        if conn is None:
            flash('❌ Database connection failed.', 'error')
            return render_template('blood_banker_registration.html')
        
        try:
            cursor = conn.cursor()
            
            # Check if email already exists
            cursor.execute("SELECT id FROM blood_banker WHERE email = ?", (email,))
            existing_banker = cursor.fetchone()
            
            if existing_banker:
                flash('❌ Email already registered. Please use a different email.', 'error')
                return render_template('blood_banker_registration.html')
            
            # Check if license number already exists
            cursor.execute("SELECT id FROM blood_banker WHERE license_number = ?", (license_number,))
            existing_license = cursor.fetchone()
            
            if existing_license:
                flash('❌ License number already registered.', 'error')
                return render_template('blood_banker_registration.html')
            
            # Insert new blood banker
            cursor.execute("""
                INSERT INTO blood_banker (name, email, password, bank_name, license_number, phone, address)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (name, email, hash_password(password), bank_name, license_number, phone, address))
            
            # Get the inserted banker ID
            banker_id = cursor.lastrowid
            
            # Add to blockchain
            block_data = {
                'type': 'blood_bank_registration',
                'banker_id': banker_id,
                'bank_name': bank_name,
                'email': email,
                'license_number': license_number,
                'timestamp': str(datetime.now())
            }
            blood_donation_blockchain.add_block(block_data)
            
            conn.commit()
            print(f"✅ Blood bank registered successfully: {bank_name} (ID: {banker_id})")
            
            flash('✅ Blood bank registration successful! You can now login.', 'success')
            return redirect(url_for('blood_banker_login'))
            
        except sqlite3.IntegrityError as e:
            flash('❌ Registration failed. Email or license number already exists.', 'error')
            print(f"❌ Integrity error: {e}")
        except Exception as e:
            flash(f'❌ Registration failed: {str(e)}', 'error')
            print(f"❌ Registration error: {e}")
        finally:
            conn.close()
    
    return render_template('blood_banker_registration.html')

@app.route('/blood_banker/login', methods=['GET', 'POST'])
def blood_banker_login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        
        conn = get_db_connection()
        if conn:
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM blood_banker WHERE email = ? AND password = ?", 
                             (email, hash_password(password)))
                banker = cursor.fetchone()
                
                if banker:
                    session['banker_id'] = banker[0]
                    session['banker_name'] = banker[1]
                    session['banker_bank_name'] = banker[4]
                    flash('Blood banker login successful!', 'success')
                    return redirect(url_for('blood_banker_dashboard'))
                else:
                    flash('Invalid blood banker credentials!', 'error')
            except Exception as e:
                flash(f'Login error: {str(e)}', 'error')
            finally:
                conn.close()
        else:
            flash('Database connection failed!', 'error')
    
    return render_template('blood_banker_login.html')

@app.route('/blood_banker/dashboard')
def blood_banker_dashboard():
    if 'banker_id' not in session:
        flash('Please login as blood banker first!', 'error')
        return redirect(url_for('blood_banker_login'))
    
    conn = get_db_connection()
    stats = {}
    if conn:
        try:
            cursor = conn.cursor()
            
            cursor.execute("SELECT blood_group, SUM(quantity_ml) as total FROM blood_inventory WHERE status = 'Available' GROUP BY blood_group")
            blood_data = cursor.fetchall()
            stats['blood_inventory'] = [{'blood_group': row[0], 'total': row[1] or 0} for row in blood_data]
            
            cursor.execute("SELECT COUNT(*) as count FROM donor")
            stats['total_donors'] = cursor.fetchone()[0]
            
        except Exception as e:
            print(f"Error fetching banker stats: {e}")
            stats = {
                'blood_inventory': [],
                'total_donors': 0
            }
        finally:
            conn.close()
    
    return render_template('blood_banker.html', stats=stats)


# =================================================================================
# --- HOSPITAL ROUTES ---
# =================================================================================
@app.route('/hospital/register', methods=['GET', 'POST'])
def hospital_registration():
    if request.method == 'POST':
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']
        license_number = request.form['license_number']
        phone = request.form['phone']
        address = request.form['address']
        specialties = request.form.get('specialties', '')
        
        print(f"🔸 Attempting to register hospital: {name}, {email}")
        
        conn = get_db_connection()
        if conn is None:
            flash('❌ Database connection failed.', 'error')
            return render_template('hospital_registration.html')
        
        try:
            cursor = conn.cursor()
            
            # Check if email already exists
            cursor.execute("SELECT id FROM hospital WHERE email = ?", (email,))
            existing_hospital = cursor.fetchone()
            
            if existing_hospital:
                flash('❌ Email already registered. Please use a different email.', 'error')
                return render_template('hospital_registration.html')
            
            # Check if license number already exists
            cursor.execute("SELECT id FROM hospital WHERE license_number = ?", (license_number,))
            existing_license = cursor.fetchone()
            
            if existing_license:
                flash('❌ License number already registered.', 'error')
                return render_template('hospital_registration.html')
            
            # Insert new hospital
            cursor.execute("""
                INSERT INTO hospital (name, email, password, license_number, phone, address, specialties)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (name, email, hash_password(password), license_number, phone, address, specialties))
            
            # Get the inserted hospital ID
            hospital_id = cursor.lastrowid
            
            # Add to blockchain
            block_data = {
                'type': 'hospital_registration',
                'hospital_id': hospital_id,
                'hospital_name': name,
                'email': email,
                'license_number': license_number,
                'timestamp': str(datetime.now())
            }
            blood_donation_blockchain.add_block(block_data)
            
            conn.commit()
            print(f"✅ Hospital registered successfully: {name} (ID: {hospital_id})")
            
            flash('✅ Hospital registration successful! You can now login.', 'success')
            return redirect(url_for('hospital_login'))
            
        except sqlite3.IntegrityError as e:
            flash('❌ Registration failed. Email or license number already exists.', 'error')
            print(f"❌ Integrity error: {e}")
        except Exception as e:
            flash(f'❌ Registration failed: {str(e)}', 'error')
            print(f"❌ Registration error: {e}")
        finally:
            conn.close()
    
    return render_template('hospital_registration.html')

@app.route('/hospital/login', methods=['GET', 'POST'])
def hospital_login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        
        conn = get_db_connection()
        if conn:
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM hospital WHERE email = ? AND password = ?", 
                             (email, hash_password(password)))
                hospital = cursor.fetchone()
                
                if hospital:
                    session['hospital_id'] = hospital[0]
                    session['hospital_name'] = hospital[1]
                    flash('Hospital login successful!', 'success')
                    return redirect(url_for('hospital_dashboard'))
                else:
                    flash('Invalid hospital credentials!', 'error')
            except Exception as e:
                flash(f'Login error: {str(e)}', 'error')
            finally:
                conn.close()
        else:
            flash('Database connection failed!', 'error')
    
    return render_template('hospital_login.html')

@app.route('/hospital/dashboard')
def hospital_dashboard():
    if 'hospital_id' not in session:
        flash('Please login as hospital first!', 'error')
        return redirect(url_for('hospital_login'))
    
    return render_template('hospital.html')

@app.route('/hospital/send_blood_request', methods=['GET', 'POST'])
def hospital_send_blood_request():
    if 'hospital_id' not in session:
        flash('Please login as hospital first!', 'error')
        return redirect(url_for('hospital_login'))
    
    if request.method == 'POST':
        blood_group = request.form['blood_group']
        quantity = request.form['quantity']
        urgency_level = request.form['urgency_level']
        purpose = request.form.get('purpose', '')
        message = request.form.get('message', '')
        
        conn = get_db_connection()
        if conn:
            try:
                cursor = conn.cursor()
                
                # Get hospital details
                cursor.execute("SELECT name FROM hospital WHERE id = ?", (session['hospital_id'],))
                hospital = cursor.fetchone()
                hospital_name = hospital[0] if hospital else "Unknown Hospital"
                
                # Insert blood request
                cursor.execute("""
                    INSERT INTO blood_requests 
                    (hospital_id, hospital_name, blood_group, quantity_ml, urgency_level, purpose, message)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (session['hospital_id'], hospital_name, blood_group, int(quantity), urgency_level, purpose, message))
                
                request_id = cursor.lastrowid
                
                # Send email alert to admin
                admin_subject = f"🚨 BLOOD REQUEST: {blood_group} - {urgency_level} Urgency"
                admin_message = f"""
                <html>
                <body>
                    <h2 style="color: #dc3545;">NEW BLOOD REQUEST</h2>
                    <div style="background: #f8f9fa; padding: 15px; border-radius: 5px;">
                        <p><strong>Hospital:</strong> {hospital_name}</p>
                        <p><strong>Blood Group:</strong> <span style="color: #dc3545; font-weight: bold;">{blood_group}</span></p>
                        <p><strong>Quantity Required:</strong> {quantity} ml</p>
                        <p><strong>Urgency Level:</strong> 
                            <span style="color: {'#28a745' if urgency_level == 'Low' else '#ffc107' if urgency_level == 'Medium' else '#fd7e14' if urgency_level == 'High' else '#dc3545'}">
                                {urgency_level}
                            </span>
                        </p>
                        <p><strong>Purpose:</strong> {purpose or 'Not specified'}</p>
                        <p><strong>Additional Message:</strong> {message or 'None'}</p>
                        <p><strong>Request Time:</strong> {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
                    </div>
                    <hr>
                    <p style="color: #6c757d;">
                        Please review this request in the admin dashboard and take appropriate action.
                    </p>
                </body>
                </html>
                """
                
                # Send to all admins 
                cursor.execute("SELECT email FROM admin")
                admins = cursor.fetchall()
                
                email_sent = False
                for admin in admins:
                    if email_config.send_email(admin[0], admin_subject, admin_message):
                        email_sent = True
                        log_email_alert('hospital', session['hospital_id'], 'admin', admin[0], admin_subject, admin_message, blood_group)
                
                conn.commit()
                
                if email_sent:
                    flash('✅ Blood request sent successfully! Admin has been notified via email.', 'success')
                else:
                    flash('✅ Blood request submitted! Admin notification will be sent shortly.', 'success')
                
                return redirect(url_for('hospital_dashboard'))
                
            except Exception as e:
                flash(f'Failed to send blood request: {str(e)}', 'error')
                print(f"❌ Blood request error: {e}")
            finally:
                conn.close()
        else:
            flash('Database connection failed!', 'error')
    
    return render_template('hospital_send_blood_request.html')


# =================================================================================
# --- DONOR ROUTES ---
# =================================================================================
@app.route('/donor/register', methods=['GET', 'POST'])
def donor_registration():
    if request.method == 'POST':
        # Get form data
        name = request.form['name']
        email = request.form['email']
        password = request.form['password']
        blood_group = request.form['blood_group']
        age = request.form['age']
        gender = request.form['gender']
        weight = request.form['weight']
        phone = request.form['phone']
        address = request.form['address']
        
        print(f"🔸 Attempting to register donor: {name}, {email}")
        
        conn = get_db_connection()
        if conn is None:
            flash('❌ Database connection failed.', 'error')
            return render_template('donor_registration.html')
        
        try:
            cursor = conn.cursor()
            
            # Check if email already exists
            cursor.execute("SELECT id FROM donor WHERE email = ?", (email,))
            existing_donor = cursor.fetchone()
            
            if existing_donor:
                flash('❌ Email already registered. Please use a different email or login.', 'error')
                return render_template('donor_registration.html')
            
            # Insert new donor
            cursor.execute("""
                INSERT INTO donor (name, email, password, blood_group, age, gender, weight, phone, address)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (name, email, hash_password(password), blood_group, int(age), gender, float(weight), phone, address))
            
            # Get the inserted donor ID
            donor_id = cursor.lastrowid
            
            # Add to blockchain
            block_data = {
                'type': 'donor_registration',
                'donor_id': donor_id,
                'donor_name': name,
                'email': email,
                'blood_group': blood_group,
                'timestamp': str(datetime.now())
            }
            blood_donation_blockchain.add_block(block_data)
            
            conn.commit()
            print(f"✅ Donor registered successfully: {name} (ID: {donor_id})")
            
            flash('✅ Registration successful! You can now login.', 'success')
            return redirect(url_for('donor_login'))
            
        except sqlite3.IntegrityError as e:
            flash('❌ Email already exists. Please use a different email.', 'error')
            print(f"❌ Integrity error: {e}")
        except Exception as e:
            flash(f'❌ Registration failed: {str(e)}', 'error')
            print(f"❌ Registration error: {e}")
        finally:
            conn.close()
    
    return render_template('donor_registration.html')

@app.route('/donor/login', methods=['GET', 'POST'])
def donor_login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']
        
        conn = get_db_connection()
        if conn:
            try:
                cursor = conn.cursor()
                cursor.execute("SELECT * FROM donor WHERE email = ? AND password = ?", 
                             (email, hash_password(password)))
                donor = cursor.fetchone()
                
                if donor:
                    session['donor_id'] = donor[0]
                    session['donor_name'] = donor[1]
                    flash('Login successful!', 'success')
                    return redirect(url_for('donor_details'))
                else:
                    flash('Invalid email or password!', 'error')
            except Exception as e:
                flash(f'Login error: {str(e)}', 'error')
            finally:
                conn.close()
        else:
            flash('Database connection failed!', 'error')
    
    return render_template('donor_login.html')

@app.route('/donor/details')
def donor_details():
    if 'donor_id' not in session:
        flash('Please login as donor first!', 'error')
        return redirect(url_for('donor_login'))
    
    conn = get_db_connection()
    donor_info = None
    donation_history = []
    
    if conn:
        try:
            cursor = conn.cursor()
            
            # Get donor information
            cursor.execute("SELECT * FROM donor WHERE id = ?", (session['donor_id'],))
            donor_row = cursor.fetchone()
            if donor_row:
                donor_info = {
                    'id': donor_row[0],
                    'name': donor_row[1],
                    'email': donor_row[2],
                    'blood_group': donor_row[4],
                    'age': donor_row[5],
                    'gender': donor_row[6],
                    'weight': donor_row[7],
                    'phone': donor_row[8],
                    'address': donor_row[9],
                    'is_available': donor_row[11]
                }
            
            # Get donation history
            cursor.execute("SELECT * FROM blood_inventory WHERE donor_id = ? ORDER BY collection_date DESC", (session['donor_id'],))
            donations = cursor.fetchall()
            for donation in donations:
                donation_history.append({
                    'id': donation[0],
                    'blood_group': donation[1],
                    'quantity_ml': donation[2],
                    'collection_date': donation[5],
                    'expiry_date': donation[6],
                    'status': donation[7],
                    'blockchain_hash': donation[8]
                })
            
        except Exception as e:
            print(f"Error fetching donor details: {e}")
        finally:
            conn.close()
    
    return render_template('donor_details.html', donor=donor_info, donations=donation_history)

@app.route('/provide_blood', methods=['GET', 'POST'])
def provide_blood():
    if 'donor_id' not in session:
        flash('Please login as donor first!', 'error')
        return redirect(url_for('donor_login'))
    
    if request.method == 'POST':
        blood_group = request.form['blood_group']
        quantity = request.form['quantity']
        collection_date = request.form['collection_date']
        
        # Calculate expiry date (42 days from collection)
        expiry_date = (datetime.strptime(collection_date, '%Y-%m-%d') + timedelta(days=42)).strftime('%Y-%m-%d')
        
        conn = get_db_connection()
        if conn:
            try:
                cursor = conn.cursor()
                
                # Add to blood inventory
                cursor.execute("""
                    INSERT INTO blood_inventory (blood_group, quantity_ml, donor_id, collection_date, expiry_date)
                    VALUES (?, ?, ?, ?, ?)
                """, (blood_group, int(quantity), session['donor_id'], collection_date, expiry_date))
                
                # Add to blockchain
                block_data = {
                    'type': 'blood_donation',
                    'donor_id': session['donor_id'],
                    'donor_name': session['donor_name'],
                    'blood_group': blood_group,
                    'quantity_ml': quantity,
                    'collection_date': collection_date,
                    'expiry_date': expiry_date,
                    'timestamp': str(datetime.now())
                }
                blockchain_hash = blood_donation_blockchain.add_block(block_data)
                
                # Update blockchain hash in database
                inventory_id = cursor.lastrowid
                cursor.execute("UPDATE blood_inventory SET blockchain_hash = ? WHERE id = ?", 
                             (blockchain_hash, inventory_id))
                
                conn.commit()
                flash('Blood donation recorded successfully on blockchain!', 'success')
                return redirect(url_for('donor_details'))
                
            except Exception as e:
                flash(f'Donation failed: {str(e)}', 'error')
                print(f"❌ Donation error: {e}")
            finally:
                conn.close()
        else:
            flash('Database connection failed!', 'error')
    
    return render_template('provide_blood.html')


# =================================================================================
# --- PUBLIC VIEW/API ROUTES ---
# =================================================================================
@app.route('/feed/patient', methods=['GET', 'POST'])
def feed_patient():
    if 'hospital_id' not in session:
        flash('Please login as hospital first!', 'error')
        return redirect(url_for('hospital_login'))
    
    if request.method == 'POST':
        name = request.form['name']
        blood_group = request.form['blood_group']
        age = request.form['age']
        gender = request.form['gender']
        required_quantity = request.form['required_quantity']
        urgency_level = request.form['urgency_level']
        
        conn = get_db_connection()
        if conn:
            try:
                cursor = conn.cursor()
                cursor.execute("""
                    INSERT INTO patient (name, hospital_id, blood_group, age, gender, required_quantity_ml, urgency_level)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (name, session['hospital_id'], blood_group, int(age), gender, int(required_quantity), urgency_level))
                
                patient_id = cursor.lastrowid
                conn.commit()
                
                # Send blood request alerts
                if urgency_level in ['High', 'Critical']:
                    # Run in background thread
                    def send_alerts():
                        send_blood_request_alert(
                            session['hospital_id'], 
                            name, 
                            blood_group, 
                            required_quantity, 
                            urgency_level
                        )
                    
                    thread = threading.Thread(target=send_alerts)
                    thread.daemon = True
                    thread.start()
                    
                    flash('Patient details added successfully! Blood request alerts have been sent to matching donors and blood banks.', 'success')
                else:
                    flash('Patient details added successfully!', 'success')
                
                return redirect(url_for('view_patients'))
            except Exception as e:
                flash(f'Failed to add patient: {str(e)}', 'error')
                print(f"❌ Patient registration error: {e}")
            finally:
                conn.close()
        else:
            flash('Database connection failed!', 'error')
    
    return render_template('feed_patient.html')

@app.route('/view/donors')
def view_donors():
    conn = get_db_connection()
    donors = []
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("SELECT id, name, blood_group, age, gender, phone, is_available FROM donor")
            donor_rows = cursor.fetchall()
            for row in donor_rows:
                donors.append({
                    'id': row[0],
                    'name': row[1],
                    'blood_group': row[2],
                    'age': row[3],
                    'gender': row[4],
                    'phone': row[5],
                    'is_available': row[6]
                })
        except Exception as e:
            print(f"Error fetching donors: {e}")
        finally:
            conn.close()
    
    return render_template('view_donors.html', donors=donors)

@app.route('/view/blood')
def view_blood():
    conn = get_db_connection()
    blood_inventory = []
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT bi.*, d.name as donor_name
                FROM blood_inventory bi 
                LEFT JOIN donor d ON bi.donor_id = d.id 
                WHERE bi.status = 'Available'
                ORDER BY bi.expiry_date ASC
            """)
            blood_rows = cursor.fetchall()
            for row in blood_rows:
                blood_inventory.append({
                    'id': row[0],
                    'blood_group': row[1],
                    'quantity_ml': row[2],
                    'donor_id': row[3],
                    'collection_date': row[5],
                    'expiry_date': row[6],
                    'status': row[7],
                    'blockchain_hash': row[8],
                    'donor_name': row[9] if row[9] else 'Unknown'
                })
        except Exception as e:
            print(f"Error fetching blood inventory: {e}")
        finally:
            conn.close()
    
    return render_template('view_blood.html', blood_inventory=blood_inventory)

@app.route('/view/patients')
def view_patients():
    conn = get_db_connection()
    patients = []
    if conn:
        try:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT p.*, h.name as hospital_name 
                FROM patient p 
                LEFT JOIN hospital h ON p.hospital_id = h.id 
                ORDER BY p.requested_date DESC
            """)
            patient_rows = cursor.fetchall()
            for row in patient_rows:
                
                # --- FIX FOR 'str object' has no attribute 'strptime' ---
                requested_date_str = row[9]
                formatted_date = requested_date_str

                if requested_date_str:
                    try:
                        # Attempt to parse the date string (e.g., 'YYYY-MM-DD HH:MM:SS')
                        dt_object = datetime.strptime(requested_date_str, '%Y-%m-%d %H:%M:%S')
                        # Format it to a display string (e.g., '2025-11-17 10:45')
                        formatted_date = dt_object.strftime('%Y-%m-%d %H:%M')
                    except ValueError:
                        # Keep the original string if parsing fails
                        pass

                patients.append({
                    'id': row[0],
                    'name': row[1],
                    'hospital_id': row[2],
                    'blood_group': row[3],
                    'age': row[4],
                    'gender': row[5],
                    'required_quantity_ml': row[6],
                    'urgency_level': row[7],
                    'status': row[8],
                    'requested_date': formatted_date, # <-- Passing the formatted string
                    'hospital_name': row[10] if row[10] else 'Unknown Hospital'
                })
        except Exception as e:
            print(f"Error fetching patients: {e}")
        finally:
            conn.close()
    
    return render_template('view_patients.html', patients=patients)

@app.route('/blockchain/explorer')
def blockchain_explorer():
    if 'admin_id' not in session:
        flash('Admin access required!', 'error')
        return redirect(url_for('admin_login'))
    
    blocks = blood_donation_blockchain.get_all_blocks()
    return render_template('blockchain_explorer.html', blocks=blocks, chain_length=blood_donation_blockchain.get_chain_length())

@app.route('/api/blockchain/verify')
def verify_blockchain():
    is_valid = blood_donation_blockchain.is_chain_valid()
    return jsonify({
        'valid': is_valid,
        'chain_length': blood_donation_blockchain.get_chain_length(),
        'timestamp': str(datetime.now())
    })

@app.route('/api/stats')
def get_system_stats():
    conn = get_db_connection()
    stats = {}
    if conn:
        try:
            cursor = conn.cursor()
            
            cursor.execute("SELECT COUNT(*) as count FROM donor")
            stats['total_donors'] = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) as count FROM blood_banker")
            stats['total_blood_bankers'] = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) as count FROM hospital")
            stats['total_hospitals'] = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) as count FROM patient")
            stats['total_patients'] = cursor.fetchone()[0]
            
            cursor.execute("SELECT COUNT(*) as count FROM blood_inventory WHERE status = 'Available'")
            stats['available_blood_units'] = cursor.fetchone()[0]
            
        except Exception as e:
            print(f"Error fetching stats: {e}")
        finally:
            conn.close()
    
    return jsonify(stats)


# =================================================================================
# --- ERROR HANDLERS AND CONTEXT PROCESSOR ---
# =================================================================================

# Error handlers
@app.errorhandler(404)
def page_not_found(e):
    return render_template('404.html'), 404

@app.errorhandler(500)
def internal_server_error(e):
    return render_template('500.html'), 500

# Context processor
@app.context_processor
def inject_today_date():
    return {'today': get_today_date()}


if __name__ == '__main__':
    print("🚀 Starting BloodChain Application...")
    print("📍 Access the application at: http://localhost:5000")
    print("🔑 Admin Login: admin / admin123")
    print("🏥 Hospital Registration: /hospital/register")
    print("🩸 Blood Bank Registration: /blood_banker/register")
    print("❤️ Donor Registration: /donor/register")
    print("📧 Email Alerts: Admin can send alerts to all users")
    print("🚨 Automatic Alerts: Hospitals trigger alerts for critical blood needs")
    print("=" * 50)
    app.run(debug=True, host='localhost', port=5000)