
# Contributors (in alphabetical order): **Dhyan Aranha, Jérémie Marquès, and Carlos Simpson**

# ITTR
Insertable Tensor Representations. This Repo contains two main files:
* **tests**: a battery of unit tests using pytest. To run the tests use the command: pytest --cov=ittr --cov-report=term-missing
* **src**: Our main source code. Contains four files:
  * `lexer.py`: This code was copied directly from Stephan Schulz's PyRes project.
  * `ittr.py`: Contains the code for the ITTR class as well as several helper functions and the unification loop.
  * `saturation.py`: Implements a batched version of Robinson's saturation algorithm using ITTR.
  * `ittr_example.py`: A test template to run the saturation algorithm.
