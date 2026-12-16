(define (problem prepare_drink_problem)
  (:domain robot1)
  (:objects
    robot1 - robot
    cup - object
    coffee_machine - object
    counterTop - object
  )
  (:init
    (at robot1 counterTop)
    (at-location cup counterTop)
    (at-location coffee_machine counterTop)
    ; Robot starts as not inaction which includes location setup.
  )
  (:goal
    (and
      ; Define the goal state here based on task requirements.
      ; For example:
      ; holding(robot1 prepared_drink)
      ; This assumes "prepared_drink" is defined or inferred appropriately in context.
      holding(robot1 cup) ; Assuming picking up the drink is holding the cup after preparation.
    )
  )
)