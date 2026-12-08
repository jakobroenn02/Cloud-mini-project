#!/usr/bin/env bash
# Build the image with Cloud Build, run database migrations, then roll out the
# web app to GKE. Run from anywhere in the repository.
#
#   deploy/deploy.sh          build the current checkout and deploy it
#   deploy/deploy.sh <tag>    deploy an image tag that is already in Artifact Registry
#
# Needs: gcloud (logged in, with access to the project), kubectl and
# gke-gcloud-auth-plugin (gcloud components install kubectl gke-gcloud-auth-plugin).
set -euo pipefail

PROJECT=cloud-project-514312
REGION=europe-west2
CLUSTER=disruptionpal
IMAGE=$REGION-docker.pkg.dev/$PROJECT/disruptionpal/web

cd "$(git rev-parse --show-toplevel)"
# kubectl and the GKE auth plugin are installed as gcloud components.
export PATH="$PATH:$(gcloud info --format='value(installation.sdk_root)')/bin"

TAG=${1:-}
if [ -z "$TAG" ]; then
  # Mark images built from uncommitted code so they are easy to spot.
  TAG=$(git rev-parse --short HEAD)$(git diff --quiet HEAD -- . ':!deploy' || echo -dirty)-$(date +%Y%m%d%H%M)
  gcloud builds submit . --project "$PROJECT" --region "$REGION" --tag "$IMAGE:$TAG"
fi
echo "Deploying $IMAGE:$TAG"

gcloud container clusters get-credentials "$CLUSTER" --region "$REGION" --project "$PROJECT"

# Record the deployed tag in both kustomizations.
perl -pi -e "s/newTag: .*/newTag: $TAG/" deploy/k8s/app/kustomization.yaml deploy/k8s/migrate/kustomization.yaml

# Namespace, service account and settings must exist before the migrate Job.
kubectl apply -f deploy/k8s/app/namespace.yaml
kubectl apply -n disruptionpal -f deploy/k8s/app/serviceaccount.yaml -f deploy/k8s/app/configmap.yaml

# Migrate before the new code goes live. Jobs are immutable, so replace it.
kubectl -n disruptionpal delete job migrate --ignore-not-found
kubectl apply -k deploy/k8s/migrate
if ! kubectl -n disruptionpal wait --for=condition=complete job/migrate --timeout=600s; then
  kubectl -n disruptionpal logs job/migrate -c migrate --tail=50 || true
  echo "Migration failed; the web app was not updated." >&2
  exit 1
fi
kubectl -n disruptionpal logs job/migrate -c migrate --tail=20

kubectl apply -k deploy/k8s/app
kubectl -n disruptionpal rollout status deployment/web --timeout=600s
kubectl -n disruptionpal get pods,hpa,ingress,managedcertificate
