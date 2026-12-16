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
      ; Goal state: holding the cup after preparation.
      holding(robot1 cup)
    )
  )
)