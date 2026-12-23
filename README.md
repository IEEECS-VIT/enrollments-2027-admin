![ieeecs-template-header](https://github.com/user-attachments/assets/c3c40c85-51a2-4a5e-82a4-c32a0223e336)

<h1 align="center">Project Name</h1>

<h4 align="center">One-line description of the project.</h4>

---

## Overview

Provide a concise description of:

- The problem being addressed  
- Why it is relevant  
- What this project aims to achieve  

---

## Architecture Overview

Provide a high-level explanation of the system design.

Include:

- Core components  
- Data flow between components  
- External integrations (if applicable)  

(Optional) Include an architecture diagram if available.

---

## Tech Stack

| Layer        | Technology Used |
|-------------|-----------------|
| Frontend    |                 |
| Backend     |                 |
| Database    |                 |
| DevOps      |                 |
| Other Tools |                 |

---

## Project Structure

Briefly describe the key directories and their purpose.

Example:

```bash
src/
├── components/
├── services/
├── utils/
├── routes/
└── main.js
```
---

## ⚙️ Setup Instructions

### 1. Clone the Repository

```bash
git clone <repository-url>
cd <project-folder>
```

### 2. Install Dependencies

Example:

```bash
npm install
```

### 3. Configure Environment Variables

Create a `.env` file in the root directory and define the required variables.

Refer to `.env.example` for the list of required keys.

### 4. Run the Project

Example:

```bash
npm run dev
```

---

## Docker Setup

### Build Image

```bash
docker build -t <project-name> .
```

### Run Container

```bash
docker run -p <port>:<port> <project-name>
```
---

## Git Hooks Setup

This repository uses custom Git hooks to enforce commit standards and branch discipline.

After cloning the repository, run the following command once:

```bash
git config core.hooksPath .hooks
```
This enables:
- Commit message validation
- Blocking direct pushes to `main`

---

## Environment Variables

List all required environment variables and briefly explain their purpose.

| Variable Name | Description |
|--------------|------------|
| DATABASE_URL | Database connection string |
| API_KEY      | Third-party API key |
| PORT         | Application port |

---

## Deployment

Describe:

- Deployment platform  
- Build steps  
- Production considerations  

---

## Testing (If Applicable)

Provide instructions to run tests.

Example:

```bash
npm test
```
---

## Project Status

- 🟢 In Development  
- 🟡 Maintenance Mode  
- 🔵 Completed  
- 🔴 Archived  




## Seed questions from CSV

Use Python 3 to seed the current cycle through the admin API. The deployed
round and subdomain must already exist. By default the script reads
`web_mcq_seed.csv` and `web_written_seed.csv` from the repository root:

```bash
python3 devtools/seed_questions.py --url https://your-api.example.com --dry-run
python3 devtools/seed_questions.py --url https://your-api.example.com
```

Enter an admin bearer token at the private prompt. `--token TOKEN` is also
available, but command-line arguments may be visible to other users or saved in
shell history. Supply CSV paths after the options to use different files. The
URL is the API base URL, including any deployment path prefix.

The script validates all input, checks existing questions, and skips exact
matches. If the same question text in the same round and subdomain has
changed content, it stops before creating anything; resolve the conflict in
the admin panel before retrying. It stops on the first request failure. A
network failure during creation can leave the result uncertain: check the
admin panel before rerunning. Reruns check the server again, but concurrent
runs can still create duplicates.
