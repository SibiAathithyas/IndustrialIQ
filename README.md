# IndustrialIQ
### AI-Driven Real-Time Industrial Predictive Maintenance and Equipment Health Analytics

IndustrialIQ is an AI-powered industrial predictive maintenance platform designed to monitor equipment, predict potential failures, estimate Remaining Useful Life (RUL), and provide actionable equipment health insights through an interactive desktop application.

## Download and Installation

**Install IndustrialIQ on Windows using the standalone installer.**

[**Download IndustrialIQ for Windows (.exe)**](https://github.com/SibiAathithyas/IndustrialIQ/releases/latest)

### Installation Instructions

1. Open the latest GitHub Release using the download link above.
2. Download the `IndustrialIQ-Setup-1.0.0.exe` installer.
3. Locate the downloaded `.exe` file on your computer.
4. Double-click the installer to launch it.
5. If Windows displays a security warning, verify that you downloaded the installer from this official repository before proceeding.
6. Follow the installation wizard instructions.
7. Choose your preferred installation directory when prompted.
8. Complete the installation process.
9. Launch IndustrialIQ using the desktop shortcut or Start Menu.
10. Register an account or sign in to access the application.

**That's it!** IndustrialIQ is ready to use.

> **Note:** The installer bundles the application frontend and backend. You do not need to install Python, Node.js, or configure the backend separately. Windows may display a SmartScreen warning because the installer is not digitally signed.

## Key Features

- **AI-Based Failure Prediction:** Predict potential equipment failures using trained Machine Learning models.
- **Remaining Useful Life (RUL) Estimation:** Estimate the remaining useful life of industrial equipment.
- **Equipment Monitoring:** Manage equipment records and monitor equipment status.
- **Maintenance Intelligence:** Analyse equipment risk and generate maintenance insights.
- **Alerts and Notifications:** View, acknowledge, and manage maintenance notifications.
- **Prediction History:** Maintain a history of failure and RUL prediction results.
- **Equipment Usage Tracking:** Track operating-hour consumption and maintenance usage.
- **Interactive Dashboard:** Visualise equipment information, prediction results, and maintenance analytics.
- **Desktop Application:** Access the platform through a standalone Windows application built with Electron.

## Technology Stack

| Component | Technologies |
|---|---|
| Frontend | HTML, CSS, JavaScript, Bootstrap |
| Desktop Framework | Electron.js |
| Backend | Python, FastAPI |
| Machine Learning | Scikit-learn |
| Data Processing | NumPy, Pandas |
| Database | SQLite, SQLAlchemy |
| Visualisation | ApexCharts |
| Packaging | PyInstaller, Electron Builder |

## Machine Learning Models

IndustrialIQ integrates trained Machine Learning models for equipment failure prediction and Remaining Useful Life estimation.

| Model | Purpose |
|---|---|
| AI4I Failure Classification Model | Predict equipment failure |
| NASA FD001 RUL Model | Estimate Remaining Useful Life |

### Datasets

- **AI4I 2020 Predictive Maintenance Dataset** – Used for failure prediction.
- **NASA C-MAPSS Dataset (FD001)** – Used for Remaining Useful Life estimation.

## System Architecture

```text
        IndustrialIQ Desktop Application
                     |
                 Electron.js
                     |
              Frontend Interface
                     |
                FastAPI Backend
                     |
          Machine Learning Models
                     |
              Prediction Engine
                     |
              SQLite Database
                     |
          Dashboard & Analytics
```

## Running from Source

For developers interested in exploring or modifying the application:

### Prerequisites

- Python 3.10+
- Node.js and npm
- Git

### Backend Setup

```bash
git clone https://github.com/SibiAathithyas/IndustrialIQ.git
cd IndustrialIQ

python -m venv .venv
```

Activate the environment on Windows:

```cmd
.venv\Scripts\activate
```

Install Python dependencies:

```bash
pip install -r requirements.txt
```

Start the backend:

```bash
python -m uvicorn src.api:app --host 127.0.0.1 --port 8000
```

### Frontend Setup

Open another terminal:

```cmd
cd Frontend
npm install
npm run build
```

Launch the Electron application:

```cmd
npm run desktop
```

> Follow the project's backend and Electron configuration when running from source. The packaged Windows installer handles application startup automatically.

## Project Structure

```text
IndustrialIQ/
│
├── Frontend/
│   ├── electron/
│   ├── src/
│   ├── gulpfile.js
│   ├── package.json
│   └── package-lock.json
│
├── models/
│   ├── ai4i_failure_classifier_rf_c.joblib
│   └── nasa_fd001_rul_random_forest.joblib
│
├── src/
│   ├── api.py
│   ├── auth.py
│   ├── database.py
│   ├── maintenance.py
│   ├── model_inference.py
│   └── ...
│
├── backend_launcher.py
├── requirements.txt
├── init_db.py
└── seed_db.py
```

## Future Improvements

- Integration with real-time industrial IoT sensor streams.
- Advanced equipment health analytics.
- Improved predictive model performance.
- Enhanced maintenance scheduling and optimisation.
- Expanded equipment failure analysis.

## Author

**Sibi Aathithyas**

GitHub: [@SibiAathithyas](https://github.com/SibiAathithyas)

## License

This project currently uses the ISC license specified in the frontend package configuration. Refer to the repository's licensing information for applicable terms.
