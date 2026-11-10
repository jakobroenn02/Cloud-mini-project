# Cloud-mini-project
This repository contains for source code for Group 2 cloud compute mini project.

Make sure you install all the dependencies in requirements.txt by running:   *pip3 install -r requirements.txt*
Check you have the correct version of django by running:                     *python -m django --version*
The result should be: *Django==6.1.2*

App idea: Disruption alert system.
App name: Disruption pal.


User logs in, and is presented with a dashboard where the user can type in their location and destination. 
The app will monitor road and public transport routes for disruptions. 
If a disruption happens on the users route, the user is alerted. 

and maybe serve the user a alternative route if possible




# Cloud Mini-Project Checklist (40 Points)

## 1. Core Requirements (18 Points)

- [ ] **REST API (6 points)**
  - [ ] Implement a dynamically generated REST API.
  - [ ] Support CRUD operations.
  - [ ] Follow REST standards (e.g., HTTP response codes).

- [ ] **External REST Service (6 points)**
  - [ ] Integrate an external REST API to complement application functionality.

- [ ] **Cloud Database (5 points)**
  - [ ] Use an external cloud database for persistent data storage.

- [ ] **Documentation (1 point)**
  - [ ] Document the application code.
  - [ ] Provide documentation in `README.md`.

## 2. Additional Requirements (22 Points)

### Task 1: Load Balancing / Scaling (10 Points)

- [ ] Implement load balancing or scaling (e.g., Kubernetes/GKE).
- [ ] Demonstrate its practical effects in the video presentation.

### Task 2: Security (12 Points)

- [ ] Serve the application over HTTPS. (3 points)
- [ ] Implement hash-based authentication. (3 points)
- [ ] Implement user accounts and access management. (3 points)
- [ ] Secure the database using role-based policies. (3 points)

## 3. Submission Requirements

- [x] Host the application code in a Git repository (public GitHub or private QMUL ITS Research GitHub).
- [ ] Record a video demonstrating the application.
- [ ] Explain what the application does and how it works.
- [ ] Upload the video to YouTube.
- [ ] Submit the Git repository URL.
- [ ] Submit the YouTube video URL.

---

**Total: 40 Points (40% of final module grade)**
