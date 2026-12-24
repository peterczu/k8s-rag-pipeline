# Kubernetes Basics

## Pods
A Pod is the smallest deployable unit in Kubernetes. It encapsulates one or more containers.
To create a simple Nginx pod, use the following command:
```bash
kubectl run nginx --image=nginx:latest --port=80