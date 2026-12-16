(define (problem bring_snacks_drinks_problem)
  (:domain robot2)
  (:objects
    robot2 - robot
    tray - object
    coffeeTable - object
    kitchenCounter - object
  )
  (:init
    (at robot2 kitchenCounter)
    (at-location tray kitchenCounter)
    (not (inaction robot2))
  )
  (:goal
    (and
      (at-location tray coffeeTable)
      (not (holding robot2 tray))
    )
  )
)